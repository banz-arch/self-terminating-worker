#!/usr/bin/env python3
"""
Self-Terminating Worker - AWS CDK App
EC2ワーカー用インフラストラクチャ定義

3スタック構成:
1. StwVpcStack - VPC/Subnet (再利用可能)
2. StwWorkerStack - EC2/IAM Role (手作業セットアップあり)
3. StwControllerStack - SQS/S3/IAM Policy (開発中に頻繁に変更)
"""
import os
from dotenv import load_dotenv
from aws_cdk import App, Environment, Tags
from stw_cdk.vpc_stack import StwVpcStack
from stw_cdk.worker_stack import StwWorkerStack
from stw_cdk.controller_stack import StwControllerStack

# 環境変数読み込み
load_dotenv()

# CDK App初期化
app = App()

# AWS環境設定
# SSHキーペアと同じリージョンにデプロイ（stw-ec2-key は us-east-1 で作成済み）
env = Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("AWS_REGION", "us-east-1")
)

# プロジェクト名
project_name = os.environ.get("PROJECT_NAME", "stw")

# =============================================================================
# Stack 1: VPC (ほぼ固定、再利用可能)
# =============================================================================
vpc_stack = StwVpcStack(
    app,
    "StwVpcStack",
    env=env,
    description="Self-Terminating Worker VPC (1 AZ, Public Subnet)"
)

# =============================================================================
# Stack 2: Worker (手作業セットアップあり)
# =============================================================================
worker_stack = StwWorkerStack(
    app,
    "StwWorkerStack",
    vpc=vpc_stack.vpc,
    env=env,
    description="Self-Terminating Worker EC2 Instance (RHEL 9)"
)
worker_stack.add_dependency(vpc_stack)

# =============================================================================
# Stack 3: Controller (SQS/S3/IAM Policy)
# =============================================================================
controller_stack = StwControllerStack(
    app,
    "StwControllerStack",
    ec2_role=worker_stack.ec2_role,
    ec2_instance_id=worker_stack.instance.instance_id,
    env=env,
    description="Self-Terminating Worker Controller (SQS/S3)"
)
controller_stack.add_dependency(worker_stack)

# =============================================================================
# Tags
# =============================================================================
Tags.of(app).add("Project", project_name)
Tags.of(app).add("ManagedBy", "AWS-CDK")
Tags.of(app).add("Environment", "demo")

# Synthesize
app.synth()
