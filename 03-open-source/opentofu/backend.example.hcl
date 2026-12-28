# Copy to backend.hcl, or let scripts/state-bucket.sh write it. backend.hcl is gitignored.
bucket = "<name>-tfstate-<suffix>"
key    = "model-swap-mvm/terraform.tfstate"
region = "us-east-1"
