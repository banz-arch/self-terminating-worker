"""
Self-Terminating Worker Stack
EC2 instance with Elastic IP and Security Group
"""
import os
from pathlib import Path
from aws_cdk import (
    Stack,
    aws_ec2 as ec2,
    aws_iam as iam,
    CfnOutput,
)
from constructs import Construct


class StwWorkerStack(Stack):
    """
    Worker Stack: GPU Worker instance
    - t3.small (PoC) または g4dn.xlarge (本番)
    - RHEL 9 AMI
    - Elastic IP
    - Security Group (SSH only)
    - IAM Role (基本権限のみ、追加権限はControllerStackで付与)
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        vpc: ec2.IVpc,
        **kwargs
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # 環境変数から設定読み込み
        instance_type_name = os.environ.get("INSTANCE_TYPE", "t3.small")
        key_pair_name = os.environ.get("KEY_PAIR_NAME", "stw-ec2-key")

        # RHEL 9 AMI（最新版を自動取得）
        rhel9_ami = ec2.MachineImage.lookup(
            name="RHEL-9*_HVM-*-x86_64-*-Hourly*-GP*",
            owners=["309956199498"],  # Red Hat official
            filters={
                "architecture": ["x86_64"],
                "root-device-type": ["ebs"],
                "virtualization-type": ["hvm"]
            }
        )

        # Security Group
        self.security_group = ec2.SecurityGroup(
            self, "StwSecurityGroup",
            vpc=vpc,
            security_group_name="stw-sg",
            description="Security Group for Self-Terminating Worker",
            allow_all_outbound=True
        )

        # Ingress Rules - SSH only
        self.security_group.add_ingress_rule(
            peer=ec2.Peer.any_ipv4(),
            connection=ec2.Port.tcp(22),
            description="SSH access"
        )

        # IAM Role for EC2 (基本権限のみ)
        self.ec2_role = iam.Role(
            self, "StwWorkerRole",
            role_name="stw-worker-role",
            assumed_by=iam.ServicePrincipal("ec2.amazonaws.com"),
            description="IAM Role for Self-Terminating Worker EC2 Instance",
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name("AmazonSSMManagedInstanceCore"),
            ]
        )

        # User Data Script (最小限)
        user_data_script = self._load_user_data()

        # Key Pair (既存のキーペアを参照)
        key_pair = ec2.KeyPair.from_key_pair_name(
            self, "StwKeyPair",
            key_pair_name=key_pair_name
        )

        # EC2 Instance
        self.instance = ec2.Instance(
            self, "StwInstance",
            instance_name="stw-worker",
            instance_type=ec2.InstanceType(instance_type_name),
            machine_image=rhel9_ami,
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC),
            security_group=self.security_group,
            role=self.ec2_role,
            key_pair=key_pair,
            block_devices=[
                ec2.BlockDevice(
                    device_name="/dev/sda1",
                    volume=ec2.BlockDeviceVolume.ebs(
                        volume_size=100,  # 100GB (vLLM model download requires ~50GB+)
                        volume_type=ec2.EbsDeviceVolumeType.GP3,
                        delete_on_termination=True,
                        encrypted=True
                    )
                )
            ],
            user_data=ec2.UserData.custom(user_data_script),
            require_imdsv2=True  # IMDSv2 強制
        )

        # Elastic IP
        self.eip = ec2.CfnEIP(
            self, "StwEIP",
            domain="vpc",
            instance_id=self.instance.instance_id
        )

        # Outputs
        CfnOutput(
            self, "InstanceId",
            value=self.instance.instance_id,
            description="EC2 Instance ID",
            export_name="StwInstanceId"
        )

        CfnOutput(
            self, "ElasticIP",
            value=self.eip.ref,
            description="Elastic IP Address",
            export_name="StwElasticIP"
        )

        CfnOutput(
            self, "SecurityGroupId",
            value=self.security_group.security_group_id,
            description="Security Group ID",
            export_name="StwSecurityGroupId"
        )

        CfnOutput(
            self, "WorkerRoleArn",
            value=self.ec2_role.role_arn,
            description="Worker IAM Role ARN",
            export_name="StwWorkerRoleArn"
        )

        CfnOutput(
            self, "SSHCommand",
            value=f"ssh -i ~/.ssh/{key_pair_name}.pem ec2-user@{self.eip.ref}",
            description="SSH Connection Command"
        )

        CfnOutput(
            self, "SCPCommand",
            value=f"scp -i ~/.ssh/{key_pair_name}.pem -r src/ systemd/ scripts/ ec2-user@{self.eip.ref}:~/stw/",
            description="SCP Command to transfer project files"
        )

        CfnOutput(
            self, "KeyPairName",
            value=key_pair_name,
            description="SSH Key Pair Name"
        )

    def _load_user_data(self) -> str:
        """
        User Data Script読み込み
        """
        user_data_path = Path(__file__).parent / "user_data.sh"
        if user_data_path.exists():
            return user_data_path.read_text()
        else:
            # デフォルトのUser Data (最小限)
            return """#!/bin/bash
set -e

# System update
sudo dnf update -y

# Install basic tools
sudo dnf install -y git curl wget python3 python3-pip

# Create working directory
mkdir -p /home/ec2-user/stw
chown ec2-user:ec2-user /home/ec2-user/stw

# Log
echo "User Data script completed at $(date)" >> /var/log/user-data.log
"""
