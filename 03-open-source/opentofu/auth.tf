# Sign-in: an Amazon Cognito user pool with its managed login (OIDC, authorization code + PKCE, public
# client: no secret in the page). Only an administrator creates users (`scripts/users.sh add <email>`), with no
# password: the person types their email on the sign-in page and Cognito emails a one-time code each time
# (passwordless sign-in with email OTP, Essentials plan, email through Amazon SES; ses.tf).
# https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html
# No self sign-up, no MFA (a demo; OTP sign-in is not compatible with required MFA).

resource "aws_cognito_user_pool" "this" {
  # Cognito can send codes only from a verified SES sender. Until the link SES emailed is clicked, the apply
  # stops here with this message; run it again after the click.
  lifecycle {
    precondition {
      condition     = aws_sesv2_email_identity.sender.verified_for_sending_status
      error_message = "The SES sender is not verified yet: click the link SES emailed to that address, then run tofu apply again."
    }
  }

  name                     = var.name
  deletion_protection      = "INACTIVE"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  mfa_configuration        = "OFF"
  user_pool_tier           = "ESSENTIALS"

  # EMAIL_OTP for people; PASSWORD only for the scripted test users (scripts/users.sh test-token).
  sign_in_policy {
    allowed_first_auth_factors = ["EMAIL_OTP", "PASSWORD"]
  }

  email_configuration {
    email_sending_account = "DEVELOPER"
    from_email_address    = var.email_sender
    source_arn            = aws_sesv2_email_identity.sender.arn
  }

  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  password_policy {
    minimum_length    = 14
    require_lowercase = true
    require_uppercase = true
    require_numbers   = true
    require_symbols   = true
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

# Managed login (version 2) shows the passwordless options; the classic hosted UI does not.
resource "aws_cognito_user_pool_domain" "this" {
  domain                = "${var.name}-${local.suffix}"
  user_pool_id          = aws_cognito_user_pool.this.id
  managed_login_version = 2
}

resource "aws_cognito_managed_login_branding" "web" {
  user_pool_id                = aws_cognito_user_pool.this.id
  client_id                   = aws_cognito_user_pool_client.web.id
  use_cognito_provided_values = true
}

# The page's client: code flow with PKCE, no client secret, access tokens of one hour.
resource "aws_cognito_user_pool_client" "web" {
  name                                 = "${var.name}-web"
  user_pool_id                         = aws_cognito_user_pool.this.id
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = concat(["${local.web_url}/"], var.extra_callback_urls)
  logout_urls                          = concat(["${local.web_url}/"], var.extra_callback_urls)
  # ALLOW_USER_AUTH: choice-based sign-in, which managed login needs for the emailed code.
  explicit_auth_flows           = ["ALLOW_USER_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
  access_token_validity         = 60
  id_token_validity             = 60
  token_validity_units {
    access_token = "minutes"
    id_token     = "minutes"
  }
}

# Tests only: AdminInitiateAuth needs IAM credentials of this account, so this client cannot be used from
# the internet. live checks sign in test users with it (scripts/users.sh test-token).
resource "aws_cognito_user_pool_client" "ops" {
  name                          = "${var.name}-ops"
  user_pool_id                  = aws_cognito_user_pool.this.id
  generate_secret               = false
  explicit_auth_flows           = ["ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  access_token_validity         = 60
  token_validity_units {
    access_token = "minutes"
  }
}
