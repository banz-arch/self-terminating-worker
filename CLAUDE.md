# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This project implements a **Self-terminating Worker** pattern for cost-optimized GPU processing with vLLM. The architecture follows three established cloud design patterns:

1. **Queue-Based Load Leveling** - SQS queue decouples request producers from GPU workers
2. **Competing Consumers** - Workers pull tasks from a shared queue (scalable to multiple VMs)
3. **Ephemeral Infrastructure** - Workers self-terminate after idle timeout (scale-to-zero)

## Architecture

```
[n8n/Client] → [SQS Queue] ← [GPU Worker (EC2)]
                                    ↓
                              [vLLM localhost:8000]
                                    ↓
                              [Auto-shutdown after idle]
```

**Key Design Decisions:**
- **Pull-based model**: Workers poll SQS rather than receiving pushed requests. This eliminates dynamic IP management and firewall complexity.
- **Self-contained workers**: All logic (vLLM readiness check, task processing, shutdown) lives in a single Python script injected via cloud-init/user-data.
- **vLLM startup wait**: Worker must poll `localhost:8000` until vLLM is ready before processing tasks.

## Configuration

Key constants in `worker.py`:
- `SQS_URL`: AWS SQS queue endpoint
- `IDLE_TIMEOUT`: Seconds of inactivity before self-shutdown (default: 600)
- `VLLM_API`: Local vLLM endpoint (default: `http://localhost:8000/v1/chat/completions`)

## Dependencies

- Python 3.x
- boto3 (AWS SDK)
- requests
- AWS credentials configured (IAM role or environment variables)
- vLLM running on localhost:8000

## AWS CLI / CDK Commands

**IMPORTANT:** Always use `--profile stw-demo` for AWS CLI commands:

```bash
# AWS CLI
aws s3 ls s3://self-terminating-worker-input-<ACCOUNT_ID>/ --profile stw-demo
aws ec2 describe-instances --profile stw-demo
aws logs tail /aws/lambda/self-terminating-worker-s3-trigger --profile stw-demo

# CDK (requires both profile and account)
cd cdk
AWS_PROFILE=stw-demo CDK_DEFAULT_ACCOUNT=$(aws sts get-caller-identity --profile stw-demo --query Account --output text) uv run cdk deploy
```

The profile `stw-demo` is configured in `cdk/.env` but AWS CLI doesn't read `.env` files automatically.
