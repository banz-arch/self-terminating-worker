"""
S3 Trigger Lambda Handler

Triggered by S3 ObjectCreated events on the input bucket.
1. Starts EC2 worker instance if stopped
2. Sends SQS message with translation task details
"""
import json
import logging
import os
import urllib.parse

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Environment variables (set by CDK)
SQS_QUEUE_URL = os.environ.get("SQS_QUEUE_URL")
OUTPUT_BUCKET = os.environ.get("OUTPUT_BUCKET")
EC2_INSTANCE_ID = os.environ.get("EC2_INSTANCE_ID")


def start_ec2_if_stopped():
    """
    Start EC2 worker instance if it's stopped.
    Non-blocking: returns immediately after sending start command.
    Errors are logged but don't stop SQS message processing.
    """
    if not EC2_INSTANCE_ID:
        logger.warning("EC2_INSTANCE_ID not configured, skipping EC2 start")
        return

    ec2 = boto3.client("ec2")

    try:
        response = ec2.describe_instances(InstanceIds=[EC2_INSTANCE_ID])
        reservations = response.get("Reservations", [])

        if not reservations or not reservations[0].get("Instances"):
            logger.error(f"EC2 instance {EC2_INSTANCE_ID} not found")
            return

        state = reservations[0]["Instances"][0]["State"]["Name"]
        logger.info(f"EC2 instance {EC2_INSTANCE_ID} state: {state}")

        if state == "stopped":
            logger.info(f"Starting EC2 instance {EC2_INSTANCE_ID}")
            ec2.start_instances(InstanceIds=[EC2_INSTANCE_ID])
            logger.info("EC2 start command sent")
        elif state == "running":
            logger.info("EC2 instance already running")
        elif state in ("pending", "stopping"):
            logger.info(f"EC2 instance in transitional state: {state}")
        else:
            logger.warning(f"EC2 instance in unexpected state: {state}")

    except Exception as e:
        logger.error(f"Failed to check/start EC2 instance: {e}")
        # Don't raise - continue to send SQS message even if EC2 start fails


def handler(event, context):
    """
    Lambda handler for S3 ObjectCreated events.

    Event format:
    {
        "Records": [
            {
                "s3": {
                    "bucket": {"name": "input-bucket"},
                    "object": {"key": "path/to/file.txt"}
                }
            }
        ]
    }
    """
    logger.info(f"Received event: {json.dumps(event)}")

    if not SQS_QUEUE_URL:
        logger.error("SQS_QUEUE_URL not configured")
        raise ValueError("SQS_QUEUE_URL environment variable is required")

    if not OUTPUT_BUCKET:
        logger.error("OUTPUT_BUCKET not configured")
        raise ValueError("OUTPUT_BUCKET environment variable is required")

    # Start EC2 worker if stopped (non-blocking)
    start_ec2_if_stopped()

    sqs = boto3.client("sqs")

    for record in event.get("Records", []):
        # Extract S3 info
        s3_info = record.get("s3", {})
        input_bucket = s3_info.get("bucket", {}).get("name")
        input_key = urllib.parse.unquote_plus(
            s3_info.get("object", {}).get("key", "")
        )

        if not input_bucket or not input_key:
            logger.warning(f"Skipping record with missing bucket/key: {record}")
            continue

        # Skip non-text files
        if not input_key.endswith((".txt", ".md", ".text")):
            logger.info(f"Skipping non-text file: {input_key}")
            continue

        # Construct output key (same path in output bucket)
        output_key = input_key

        # Create SQS message (format expected by worker.py)
        message = {
            "input_bucket": input_bucket,
            "input_key": input_key,
            "output_bucket": OUTPUT_BUCKET,
            "output_key": output_key,
        }

        logger.info(f"Sending SQS message: {json.dumps(message)}")

        # Send to SQS
        response = sqs.send_message(
            QueueUrl=SQS_QUEUE_URL,
            MessageBody=json.dumps(message),
        )

        logger.info(f"SQS message sent: {response['MessageId']}")

    return {"statusCode": 200, "body": json.dumps({"message": "OK"})}
