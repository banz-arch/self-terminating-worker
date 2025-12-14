"""
Self-Terminating Worker Controller Stack
SQS Queue, S3 Buckets, Lambda, IAM Policy for EC2
"""
import os
from pathlib import Path
from aws_cdk import (
    Stack,
    Duration,
    RemovalPolicy,
    aws_sqs as sqs,
    aws_s3 as s3,
    aws_s3_notifications as s3n,
    aws_iam as iam,
    aws_lambda as lambda_,
    CfnOutput,
    Fn,
)
from constructs import Construct


class StwControllerStack(Stack):
    """
    Controller Stack: SQS/S3/Lambda/IAM
    - SQS Queue (translation-queue)
    - S3 Input Bucket
    - S3 Output Bucket
    - Lambda (S3 trigger -> SQS)
    - IAM Policy for EC2 (SQS/S3/EC2 Stop権限)
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        ec2_role: iam.IRole,
        ec2_instance_id: str,
        **kwargs
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # プロジェクト名
        project_name = os.environ.get("PROJECT_NAME", "stw")

        # SQS Queue
        self.queue = sqs.Queue(
            self, "TranslationQueue",
            queue_name=f"{project_name}-translation-queue",
            visibility_timeout=Duration.seconds(600),  # 10分
            retention_period=Duration.days(4),
            receive_message_wait_time=Duration.seconds(20),  # Long polling
        )

        # S3 Input Bucket
        self.input_bucket = s3.Bucket(
            self, "InputBucket",
            bucket_name=f"{project_name}-input-{self.account}",
            removal_policy=RemovalPolicy.DESTROY,  # PoC用: destroy時に削除
            auto_delete_objects=True,  # PoC用: オブジェクトも自動削除
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
        )

        # S3 Output Bucket
        self.output_bucket = s3.Bucket(
            self, "OutputBucket",
            bucket_name=f"{project_name}-output-{self.account}",
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
        )

        # IAM Policy for EC2 Worker
        worker_policy = iam.Policy(
            self, "WorkerPolicy",
            policy_name=f"{project_name}-worker-policy",
            statements=[
                # SQS permissions
                iam.PolicyStatement(
                    sid="SQSAccess",
                    effect=iam.Effect.ALLOW,
                    actions=[
                        "sqs:ReceiveMessage",
                        "sqs:DeleteMessage",
                        "sqs:GetQueueAttributes",
                    ],
                    resources=[self.queue.queue_arn],
                ),
                # S3 Input Bucket - Read
                iam.PolicyStatement(
                    sid="S3InputRead",
                    effect=iam.Effect.ALLOW,
                    actions=[
                        "s3:GetObject",
                    ],
                    resources=[f"{self.input_bucket.bucket_arn}/*"],
                ),
                # S3 Output Bucket - Write
                iam.PolicyStatement(
                    sid="S3OutputWrite",
                    effect=iam.Effect.ALLOW,
                    actions=[
                        "s3:PutObject",
                    ],
                    resources=[f"{self.output_bucket.bucket_arn}/*"],
                ),
                # EC2 Stop (self only)
                iam.PolicyStatement(
                    sid="EC2StopSelf",
                    effect=iam.Effect.ALLOW,
                    actions=[
                        "ec2:StopInstances",
                    ],
                    resources=[
                        f"arn:aws:ec2:{self.region}:{self.account}:instance/{ec2_instance_id}"
                    ],
                ),
                # Secrets Manager (optional, for Slack webhook)
                iam.PolicyStatement(
                    sid="SecretsManagerRead",
                    effect=iam.Effect.ALLOW,
                    actions=[
                        "secretsmanager:GetSecretValue",
                    ],
                    resources=[
                        f"arn:aws:secretsmanager:{self.region}:{self.account}:secret:{project_name}/*"
                    ],
                ),
            ],
        )

        # Attach policy to EC2 role
        worker_policy.attach_to_role(ec2_role)

        # =====================================================
        # Lambda: S3 Trigger -> SQS
        # =====================================================

        # Lambda code path
        lambda_code_path = Path(__file__).parent.parent / "lambda" / "s3_trigger"

        # Lambda Function
        self.s3_trigger_lambda = lambda_.Function(
            self,
            "S3TriggerLambda",
            function_name=f"{project_name}-s3-trigger",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=lambda_.Code.from_asset(str(lambda_code_path)),
            timeout=Duration.seconds(60),
            memory_size=128,
            environment={
                "SQS_QUEUE_URL": self.queue.queue_url,
                "OUTPUT_BUCKET": self.output_bucket.bucket_name,
                "EC2_INSTANCE_ID": ec2_instance_id,
            },
            description="S3 ObjectCreated -> SQS message for translation + EC2 start",
        )

        # Grant Lambda permission to send messages to SQS
        self.queue.grant_send_messages(self.s3_trigger_lambda)

        # Grant Lambda permission to start/describe EC2 instance
        self.s3_trigger_lambda.add_to_role_policy(
            iam.PolicyStatement(
                sid="EC2StartAndDescribe",
                effect=iam.Effect.ALLOW,
                actions=[
                    "ec2:StartInstances",
                    "ec2:DescribeInstances",
                ],
                resources=["*"],  # DescribeInstances requires * resource
                conditions={
                    "StringEquals": {
                        "ec2:ResourceTag/Project": project_name,
                    }
                } if False else None,  # TODO: Add tag condition for production
            )
        )

        # Add S3 event notification (ObjectCreated -> Lambda)
        # Filter: only .txt and .md files
        self.input_bucket.add_event_notification(
            s3.EventType.OBJECT_CREATED,
            s3n.LambdaDestination(self.s3_trigger_lambda),
            s3.NotificationKeyFilter(suffix=".txt"),
        )
        self.input_bucket.add_event_notification(
            s3.EventType.OBJECT_CREATED,
            s3n.LambdaDestination(self.s3_trigger_lambda),
            s3.NotificationKeyFilter(suffix=".md"),
        )

        # Outputs
        CfnOutput(
            self, "QueueUrl",
            value=self.queue.queue_url,
            description="SQS Queue URL",
            export_name="StwQueueUrl"
        )

        CfnOutput(
            self, "QueueArn",
            value=self.queue.queue_arn,
            description="SQS Queue ARN",
            export_name="StwQueueArn"
        )

        CfnOutput(
            self, "InputBucketName",
            value=self.input_bucket.bucket_name,
            description="S3 Input Bucket Name",
            export_name="StwInputBucketName"
        )

        CfnOutput(
            self, "OutputBucketName",
            value=self.output_bucket.bucket_name,
            description="S3 Output Bucket Name",
            export_name="StwOutputBucketName"
        )

        CfnOutput(
            self, "SystemdEnvConfig",
            value=(
                f'Environment="SQS_QUEUE_URL={self.queue.queue_url}"\n'
                f'# Input: s3://{self.input_bucket.bucket_name}/\n'
                f'# Output: s3://{self.output_bucket.bucket_name}/'
            ),
            description="Environment config for systemd service"
        )

        CfnOutput(
            self, "LambdaFunctionArn",
            value=self.s3_trigger_lambda.function_arn,
            description="S3 Trigger Lambda Function ARN",
            export_name="StwLambdaFunctionArn"
        )
