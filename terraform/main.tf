terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }
}

provider "aws" {
  region = "ap-south-1"
}

resource "random_id" "bucket_suffix" {
  byte_length = 4
}

# 1. Central Data Lake S3 Bucket
resource "aws_s3_bucket" "datalake" {
  bucket = "exam-prep-datalake-${random_id.bucket_suffix.hex}"
}

# 2. AES-256 Encryption at Rest (DPDP Act 2023 compliance)
resource "aws_s3_bucket_server_side_encryption_configuration" "datalake_encryption" {
  bucket = aws_s3_bucket.datalake.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# 3. Block All Public Access
resource "aws_s3_bucket_public_access_block" "datalake_block_public" {
  bucket                  = aws_s3_bucket.datalake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# 4. Dedicated IAM Bot User for Ingestion Scripts
resource "aws_iam_user" "lake_bot" {
  name = "exam-lake-bot"
}

resource "aws_iam_user_policy" "lake_bot_s3_policy" {
  name = "exam-lake-bot-s3-access"
  user = aws_iam_user.lake_bot.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:*"]
        Resource = [
          aws_s3_bucket.datalake.arn,
          "${aws_s3_bucket.datalake.arn}/*"
        ]
      }
    ]
  })
}

# 5. Access Keys for Python Scripts
resource "aws_iam_access_key" "lake_bot_key" {
  user = aws_iam_user.lake_bot.name
}

# 6. Outputs
output "bucket_name" {
  value = aws_s3_bucket.datalake.bucket
}

output "access_key_id" {
  value = aws_iam_access_key.lake_bot_key.id
}

output "secret_access_key" {
  value     = aws_iam_access_key.lake_bot_key.secret
  sensitive = true
}