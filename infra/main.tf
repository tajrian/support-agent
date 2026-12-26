# One server that runs the whole system, and a place for its images.
#   terraform init && terraform plan      (creates nothing)
#   terraform apply                       (asks before it creates anything)

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "region" {
  default = "ap-south-1" # Mumbai, the closest to Bangladesh
}

variable "budget_email" {
  description = "Gets an email if the month's cost passes USD 20. Empty: no alert."
  default     = ""
}

provider "aws" {
  region = var.region
  default_tags { tags = { project = "support-agent" } }
}

data "aws_vpc" "default" { default = true }

# Ubuntu 24.04 for ARM, published by Canonical.
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
}

# Every release is an image with its own tag. Tags can't be overwritten, so a rollback
# always gets exactly what ran before.
resource "aws_ecr_repository" "app" {
  name                 = "support-agent"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true
}

# Only the web ports. There is no SSH: commands go through AWS Systems Manager, which
# checks who you are and keeps a record.
resource "aws_security_group" "web" {
  name        = "support-agent-web"
  description = "HTTP and HTTPS in, everything out"
  vpc_id      = data.aws_vpc.default.id

  dynamic "ingress" {
    for_each = [80, 443]
    content {
      from_port   = ingress.value
      to_port     = ingress.value
      protocol    = "tcp"
      cidr_blocks = ["0.0.0.0/0"]
    }
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_iam_role" "server" {
  name = "support-agent-server"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "server" {
  for_each = toset([
    "AmazonSSMManagedInstanceCore",       # take commands from Systems Manager
    "AmazonEC2ContainerRegistryPullOnly", # download our images
  ])
  role       = aws_iam_role.server.name
  policy_arn = "arn:aws:iam::aws:policy/${each.value}"
}

resource "aws_iam_instance_profile" "server" {
  name = "support-agent-server"
  role = aws_iam_role.server.name
}

resource "aws_instance" "server" {
  ami                    = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type          = "t4g.small" # 2 processors, 2 GB
  vpc_security_group_ids = [aws_security_group.web.id]
  iam_instance_profile   = aws_iam_instance_profile.server.name

  user_data = templatefile("${path.module}/first_boot.sh", {
    region = var.region
    image  = aws_ecr_repository.app.repository_url
    deploy = file("${path.module}/../deploy/deploy.sh")
    staff  = file("${path.module}/../deploy/staff_logins.sh")
  })

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # containers can't use the server's permissions
  }

  credit_specification { cpu_credits = "standard" } # never costs extra when busy

  # The database is on this server, so a newer Ubuntu image must not replace it.
  lifecycle { ignore_changes = [ami, user_data] }
  tags = { Name = "support-agent" }
}

# An address that stays the same after a restart.
resource "aws_eip" "server" {
  instance = aws_instance.server.id
}

resource "aws_budgets_budget" "month" {
  count        = var.budget_email == "" ? 0 : 1
  name         = "support-agent"
  budget_type  = "COST"
  limit_amount = "20"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_email]
  }
}

output "url" {
  # sslip.io turns the address into a name, which the HTTPS certificate needs.
  value = "https://${replace(aws_eip.server.public_ip, ".", "-")}.sslip.io"
}

output "server" { value = aws_instance.server.id }
output "image" { value = aws_ecr_repository.app.repository_url }
