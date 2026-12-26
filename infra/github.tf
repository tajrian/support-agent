# Lets GitHub put a release online, and nothing else. No AWS key is stored in GitHub: each
# run proves who it is and gets access for a short time.

variable "github_repository" {
  description = "As GitHub names it in its tokens. The numbers stay the same if it is renamed."
  default     = "tajrian@17238731/support-agent@1512183757"
}

data "aws_caller_identity" "me" {}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

# The only command GitHub may run on the server: "deploy", with a release name.
resource "aws_ssm_document" "deploy" {
  name            = "support-agent-deploy"
  document_type   = "Command"
  document_format = "JSON"
  content = jsonencode({
    schemaVersion = "2.2"
    description   = "Put a release online, or go back to the one before"
    parameters = {
      release = {
        type           = "String"
        description    = "A release name, or rollback"
        allowedPattern = "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
      }
    }
    mainSteps = [{
      action = "aws:runShellScript"
      name   = "deploy"
      inputs = {
        timeoutSeconds = "600"
        runCommand     = ["/usr/local/bin/deploy '{{ release }}' 2>&1"]
      }
    }]
  })
}

resource "aws_iam_role" "github" {
  name = "support-agent-github"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          # Only runs on the main branch. Pull requests and other branches get nothing.
          "token.actions.githubusercontent.com:sub" = "repo:${var.github_repository}:ref:refs/heads/main"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "github" {
  name = "deploy"
  role = aws_iam_role.github.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "SignInToTheImageStore"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid    = "AddImages"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
          "ecr:DescribeImages", "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = aws_ecr_repository.app.arn
      },
      {
        Sid      = "RunOnlyTheDeployCommandOnOurServer"
        Effect   = "Allow"
        Action   = "ssm:SendCommand"
        Resource = [aws_ssm_document.deploy.arn, aws_instance.server.arn]
      },
      {
        Sid      = "ReadTheResult"
        Effect   = "Allow"
        Action   = "ssm:GetCommandInvocation"
        Resource = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.me.account_id}:*"
      },
    ]
  })
}

output "github_role" { value = aws_iam_role.github.arn }
