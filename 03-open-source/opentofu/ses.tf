# Sign-in codes by email need Cognito's "developer" email configuration on an Amazon SES identity
# (Cognito "Email settings": email OTP requires the Essentials plan and Amazon SES):
# https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-email.html
resource "aws_sesv2_email_identity" "sender" {
  email_identity = var.email_sender
}
