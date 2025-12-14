#!/usr/bin/env python3
"""
Self-Terminating Translation Worker

This worker:
1. Waits for vLLM service to be ready
2. Polls SQS for translation tasks
3. Downloads Japanese text from S3, translates to English via vLLM
4. Uploads translated text to S3
5. Sends Slack notification
6. Self-terminates after idle timeout
"""

import json
import logging
import os
import sys
import time
from typing import Optional

import boto3
import requests
from botocore.exceptions import ClientError

# Logging configuration
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("translation-worker")

# Constants
VLLM_ENDPOINT = "http://localhost:8000/v1/chat/completions"
VLLM_HEALTH_ENDPOINT = "http://localhost:8000/health"
IMDS_TOKEN_URL = "http://169.254.169.254/latest/api/token"
IMDS_INSTANCE_ID_URL = "http://169.254.169.254/latest/meta-data/instance-id"

# Translation prompt template for global customer support
# Translates any language -> Japanese for Japanese support team
SYSTEM_PROMPT = (
    "You are a professional translator for a global customer support team in Japan. "
    "Translate the following customer inquiry into Japanese.\n\n"
    "Output format:\n"
    "【翻訳】\n<Japanese translation>\n\n"
    "【原文】\n<Original text>\n\n"
    "【注意事項】\n"
    "<Cultural context and nuances from the customer's perspective that Japanese operators should know. "
    "Focus on: local customs, communication style differences, what the customer likely expects based on their culture. "
    "Do NOT write about translation alternatives or Japanese language correctness. "
    "If no notable cultural context, write 'なし'>"
)


def get_config() -> dict:
    """
    Load configuration from environment variables.
    Returns dict with all config values, using defaults where appropriate.
    Raises ValueError if required config is missing.
    """
    config = {
        "sqs_queue_url": os.environ.get("SQS_QUEUE_URL"),
        "aws_region": os.environ.get("AWS_REGION", "us-east-1"),
        "vllm_model": os.environ.get("VLLM_MODEL", "mistralai/Ministral-3-8B-Instruct-2512"),
        "idle_timeout_seconds": int(os.environ.get("IDLE_TIMEOUT_SECONDS", "600")),
        "slack_secret_name": os.environ.get("SLACK_SECRET_NAME"),  # Optional, TODO
        "discord_secret_name": os.environ.get("DISCORD_SECRET_NAME"),  # Optional
        "vllm_startup_timeout": int(os.environ.get("VLLM_STARTUP_TIMEOUT", "600")),
        "dummy_mode": os.environ.get("DUMMY_MODE", "false").lower() == "true",
    }

    # Validate required config
    if not config["sqs_queue_url"]:
        raise ValueError("SQS_QUEUE_URL environment variable is required")

    return config


def get_instance_id() -> str:
    """
    Get EC2 instance ID from instance metadata service (IMDSv2).
    Uses token-based authentication for security.
    Returns: Instance ID string (e.g., 'i-0123456789abcdef0')
    """
    # Get IMDSv2 token
    token_response = requests.put(
        IMDS_TOKEN_URL,
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "21600"},
        timeout=5,
    )
    token_response.raise_for_status()
    token = token_response.text

    # Get instance ID using token
    instance_id_response = requests.get(
        IMDS_INSTANCE_ID_URL,
        headers={"X-aws-ec2-metadata-token": token},
        timeout=5,
    )
    instance_id_response.raise_for_status()
    return instance_id_response.text


def get_slack_webhook_url(secret_name: str, region: str) -> str:
    """
    Retrieve Slack webhook URL from AWS Secrets Manager.
    TODO: Not implemented yet. Use Discord notification instead.
    Args:
        secret_name: Name of the secret in Secrets Manager
        region: AWS region
    Returns: Slack webhook URL string
    Raises: ClientError if secret not found
    """
    client = boto3.client("secretsmanager", region_name=region)
    response = client.get_secret_value(SecretId=secret_name)
    secret = json.loads(response["SecretString"])
    return secret["webhook_url"]


def get_discord_webhook_url(secret_name: str, region: str) -> str:
    """
    Retrieve Discord webhook URL from AWS Secrets Manager.
    Args:
        secret_name: Name of the secret in Secrets Manager
        region: AWS region
    Returns: Discord webhook URL string
    Raises: ClientError if secret not found
    """
    client = boto3.client("secretsmanager", region_name=region)
    response = client.get_secret_value(SecretId=secret_name)
    secret = json.loads(response["SecretString"])
    return secret["webhook_url"]


def wait_for_vllm(timeout_seconds: int = 600) -> bool:
    """
    Wait for vLLM to be ready by polling /health endpoint.
    Uses exponential backoff starting at 5 seconds.
    Args:
        timeout_seconds: Maximum time to wait (default 600 = 10 minutes)
    Returns: True if vLLM is ready, False if timeout
    """
    start_time = time.time()
    wait_interval = 5  # Start with 5 seconds
    max_interval = 30  # Max 30 seconds between retries

    logger.info("Waiting for vLLM to be ready...")

    while time.time() - start_time < timeout_seconds:
        try:
            response = requests.get(VLLM_HEALTH_ENDPOINT, timeout=5)
            if response.status_code == 200:
                logger.info("vLLM is ready!")
                return True
        except requests.RequestException:
            pass

        elapsed = int(time.time() - start_time)
        logger.info(f"vLLM not ready yet. Waiting... ({elapsed}s elapsed)")
        time.sleep(wait_interval)

        # Exponential backoff with cap
        wait_interval = min(wait_interval * 1.5, max_interval)

    logger.error(f"vLLM did not become ready within {timeout_seconds} seconds")
    return False


def download_from_s3(bucket: str, key: str, region: str) -> str:
    """
    Download text file from S3.
    Args:
        bucket: S3 bucket name
        key: S3 object key
        region: AWS region
    Returns: File contents as string (UTF-8)
    Raises: ClientError if download fails
    """
    s3 = boto3.client("s3", region_name=region)
    response = s3.get_object(Bucket=bucket, Key=key)
    return response["Body"].read().decode("utf-8")


def upload_to_s3(bucket: str, key: str, content: str, region: str) -> None:
    """
    Upload text content to S3.
    Args:
        bucket: S3 bucket name
        key: S3 object key
        content: Text content to upload (UTF-8)
        region: AWS region
    Raises: ClientError if upload fails
    """
    s3 = boto3.client("s3", region_name=region)
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=content.encode("utf-8"),
        ContentType="text/plain; charset=utf-8",
    )


def translate_text(text: str, model: str = "qwen", dummy_mode: bool = False) -> str:
    """
    Translate Japanese text to English using vLLM.
    Uses /v1/chat/completions endpoint with approved prompt template.
    Args:
        text: Japanese text to translate
        model: Model name (default: qwen)
        dummy_mode: If True, return input text as-is (for testing without vLLM)
    Returns: English translation (or input text in dummy mode)
    Raises: requests.RequestException if API call fails
    """
    if dummy_mode:
        logger.info("DUMMY MODE: Returning input text as-is")
        return text

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        "temperature": 0.3,
    }

    response = requests.post(
        VLLM_ENDPOINT,
        json=payload,
        headers={"Content-Type": "application/json"},
        timeout=300,  # 5 minutes timeout for long texts
    )
    response.raise_for_status()

    result = response.json()
    return result["choices"][0]["message"]["content"]


def send_slack_notification(
    webhook_url: str, input_path: str, output_path: str
) -> None:
    """
    Send notification to Slack webhook.
    TODO: Not implemented yet. Use Discord notification instead.
    Args:
        webhook_url: Slack incoming webhook URL
        input_path: S3 input path (for display)
        output_path: S3 output path (for display)
    Raises: requests.RequestException if notification fails
    """
    payload = {
        "text": "Translation completed",
        "blocks": [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        ":white_check_mark: *Translation Completed*\n\n"
                        f"*Input:* `{input_path}`\n"
                        f"*Output:* `{output_path}`"
                    ),
                },
            }
        ],
    }

    response = requests.post(
        webhook_url,
        json=payload,
        headers={"Content-Type": "application/json"},
        timeout=10,
    )
    response.raise_for_status()


def send_discord_notification(
    webhook_url: str, input_path: str, output_path: str, translated_content: str
) -> None:
    """
    Send notification to Discord webhook with translated content.
    Args:
        webhook_url: Discord webhook URL
        input_path: S3 input path (for display)
        output_path: S3 output path (for display)
        translated_content: The translated text to include in notification
    Raises: requests.RequestException if notification fails
    """
    # Truncate content if too long for Discord (embed field max ~1024 chars)
    max_content_length = 1800
    display_content = translated_content
    if len(translated_content) > max_content_length:
        display_content = translated_content[:max_content_length] + "\n... (truncated)"

    payload = {
        "content": "📬 **海外からのお問い合わせが届きました**\n翻訳と原文を添付しますので、ご確認をお願いします。",
        "embeds": [
            {
                "title": "翻訳完了",
                "color": 5763719,  # Green color
                "fields": [
                    {"name": "入力ファイル", "value": f"`{input_path}`", "inline": False},
                    {"name": "出力ファイル", "value": f"`{output_path}`", "inline": False},
                ],
            },
            {
                "title": "翻訳結果",
                "description": f"```\n{display_content}\n```",
                "color": 3447003,  # Blue color
            },
        ],
    }

    response = requests.post(
        webhook_url,
        json=payload,
        headers={"Content-Type": "application/json"},
        timeout=10,
    )
    response.raise_for_status()


def process_message(
    message: dict,
    slack_webhook_url: Optional[str],
    discord_webhook_url: Optional[str],
    model: str,
    region: str,
    dummy_mode: bool = False,
) -> bool:
    """
    Process a single SQS message.
    1. Parse message body for bucket/key info
    2. Download input from S3
    3. Translate via vLLM (or return as-is in dummy mode)
    4. Upload result to S3
    5. Send notification (Discord or Slack if configured)
    Args:
        message: SQS message dict
        slack_webhook_url: Slack webhook URL (optional, TODO)
        discord_webhook_url: Discord webhook URL (optional)
        model: vLLM model name
        region: AWS region
        dummy_mode: If True, skip vLLM and return input as-is
    Returns: True if successful, False otherwise
    """
    try:
        body = json.loads(message["Body"])
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in message body: {e}")
        return False  # Return False to indicate message should be deleted (malformed)

    # Validate required fields
    required_fields = ["input_bucket", "input_key", "output_bucket", "output_key"]
    for field in required_fields:
        if field not in body:
            logger.error(f"Missing required field: {field}")
            return False  # Malformed message, delete it

    input_bucket = body["input_bucket"]
    input_key = body["input_key"]
    output_bucket = body["output_bucket"]
    output_key = body["output_key"]

    input_path = f"s3://{input_bucket}/{input_key}"
    output_path = f"s3://{output_bucket}/{output_key}"

    logger.info(f"Processing: {input_path} -> {output_path}")

    # Download from S3
    try:
        japanese_text = download_from_s3(input_bucket, input_key, region)
        logger.info(f"Downloaded {len(japanese_text)} characters from S3")
    except ClientError as e:
        logger.error(f"Failed to download from S3: {e}")
        raise  # Re-raise to keep message in queue

    # Translate (or pass-through in dummy mode)
    try:
        english_text = translate_text(japanese_text, model, dummy_mode)
        logger.info(f"Translation complete: {len(english_text)} characters")
    except requests.RequestException as e:
        logger.error(f"Translation failed: {e}")
        raise  # Re-raise to keep message in queue

    # Upload to S3
    try:
        upload_to_s3(output_bucket, output_key, english_text, region)
        logger.info(f"Uploaded translation to {output_path}")
    except ClientError as e:
        logger.error(f"Failed to upload to S3: {e}")
        raise  # Re-raise to keep message in queue

    # Send notification (Discord preferred, Slack as fallback)
    # Non-fatal if fails - translation succeeded regardless
    if discord_webhook_url:
        try:
            send_discord_notification(
                discord_webhook_url, input_path, output_path, english_text
            )
            logger.info("Discord notification sent")
        except requests.RequestException as e:
            logger.warning(f"Failed to send Discord notification: {e}")
    elif slack_webhook_url:
        try:
            send_slack_notification(slack_webhook_url, input_path, output_path)
            logger.info("Slack notification sent")
        except requests.RequestException as e:
            logger.warning(f"Failed to send Slack notification: {e}")
    else:
        logger.info("Notification skipped (not configured)")

    return True


def stop_instance(instance_id: str, region: str) -> None:
    """
    Stop the EC2 instance (self-termination).
    Uses ec2:StopInstances API call.
    Args:
        instance_id: EC2 instance ID
        region: AWS region
    """
    logger.info(f"Stopping instance {instance_id}...")
    ec2 = boto3.client("ec2", region_name=region)
    ec2.stop_instances(InstanceIds=[instance_id])
    logger.info("Stop command sent. Instance will stop shortly.")


def main() -> None:
    """
    Main worker loop.
    1. Load configuration
    2. Get instance ID
    3. Get Discord/Slack webhook from Secrets Manager (optional)
    4. Wait for vLLM to be ready (skip in dummy mode)
    5. Enter main polling loop:
       - Poll SQS with 20-second long polling
       - Process messages if available
       - Track idle time
       - Stop instance if idle timeout exceeded
    """
    logger.info("=== Self-Terminating Translation Worker Starting ===")

    # Load configuration
    try:
        config = get_config()
        logger.info(f"Configuration loaded. Region: {config['aws_region']}")
        if config["dummy_mode"]:
            logger.info("*** DUMMY MODE ENABLED - vLLM will be skipped ***")
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        sys.exit(1)

    # Get instance ID
    try:
        instance_id = get_instance_id()
        logger.info(f"Instance ID: {instance_id}")
    except requests.RequestException as e:
        logger.error(f"Failed to get instance ID: {e}")
        sys.exit(1)

    # Get Discord webhook URL (optional, preferred)
    discord_webhook_url: Optional[str] = None
    if config["discord_secret_name"]:
        try:
            discord_webhook_url = get_discord_webhook_url(
                config["discord_secret_name"], config["aws_region"]
            )
            logger.info("Discord webhook URL retrieved from Secrets Manager")
        except ClientError as e:
            logger.warning(f"Failed to get Discord webhook URL: {e}")
            logger.warning("Discord notifications will be disabled")

    # Get Slack webhook URL (optional, fallback - TODO: not fully tested)
    slack_webhook_url: Optional[str] = None
    if config["slack_secret_name"] and not discord_webhook_url:
        try:
            slack_webhook_url = get_slack_webhook_url(
                config["slack_secret_name"], config["aws_region"]
            )
            logger.info("Slack webhook URL retrieved from Secrets Manager")
        except ClientError as e:
            logger.warning(f"Failed to get Slack webhook URL: {e}")
            logger.warning("Slack notifications will be disabled")

    if not discord_webhook_url and not slack_webhook_url:
        logger.info("Notifications disabled (no webhook configured)")

    # Wait for vLLM to be ready (skip in dummy mode)
    if config["dummy_mode"]:
        logger.info("Skipping vLLM startup wait (dummy mode)")
    else:
        if not wait_for_vllm(config["vllm_startup_timeout"]):
            logger.error("vLLM startup timeout. Exiting.")
            sys.exit(1)

    # Initialize SQS client
    sqs = boto3.client("sqs", region_name=config["aws_region"])
    last_job_time = time.time()

    logger.info("Entering main loop. Polling SQS for messages...")

    while True:
        # Poll SQS with long polling
        try:
            response = sqs.receive_message(
                QueueUrl=config["sqs_queue_url"],
                MaxNumberOfMessages=1,
                WaitTimeSeconds=20,
            )
        except ClientError as e:
            logger.error(f"SQS receive error: {e}")
            time.sleep(5)
            continue

        if "Messages" in response:
            message = response["Messages"][0]
            receipt_handle = message["ReceiptHandle"]

            logger.info(f"Received message: {message['MessageId']}")

            try:
                success = process_message(
                    message,
                    slack_webhook_url,
                    discord_webhook_url,
                    config["vllm_model"],
                    config["aws_region"],
                    config["dummy_mode"],
                )

                if success:
                    # Delete message on success
                    sqs.delete_message(
                        QueueUrl=config["sqs_queue_url"],
                        ReceiptHandle=receipt_handle,
                    )
                    logger.info("Message processed and deleted")
                else:
                    # Malformed message - delete it (won't succeed on retry)
                    sqs.delete_message(
                        QueueUrl=config["sqs_queue_url"],
                        ReceiptHandle=receipt_handle,
                    )
                    logger.info("Malformed message deleted")

                # Update last job time
                last_job_time = time.time()

            except Exception as e:
                # Processing failed - message stays in queue
                logger.error(f"Message processing failed: {e}")
                # Don't update last_job_time - this wasn't successful work

        else:
            # No messages - check idle timeout
            idle_duration = time.time() - last_job_time

            if idle_duration > config["idle_timeout_seconds"]:
                logger.info(
                    f"Idle timeout ({config['idle_timeout_seconds']}s) exceeded. "
                    "Initiating self-stop..."
                )
                stop_instance(instance_id, config["aws_region"])
                break

            logger.info(f"No messages. Idle for {int(idle_duration)}s...")


if __name__ == "__main__":
    main()
