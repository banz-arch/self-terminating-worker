"""
Self-Terminating Worker VPC Stack
1 AZ, 1 Public Subnet構成
"""
from aws_cdk import (
    Stack,
    aws_ec2 as ec2,
    CfnOutput
)
from constructs import Construct


class StwVpcStack(Stack):
    """
    VPC Stack: シンプルな1 AZ構成
    - 1つのAvailability Zone
    - 1つのPublic Subnet
    - Internet Gateway
    - NAT Gateway なし（コスト削減）
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # VPC作成（シンプル構成）
        self.vpc = ec2.Vpc(
            self, "StwVpc",
            vpc_name="stw-vpc",
            ip_addresses=ec2.IpAddresses.cidr("10.0.0.0/16"),
            max_azs=1,  # 1つのAZのみ使用
            nat_gateways=0,  # NAT Gatewayなし（コスト削減）
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="Public",
                    subnet_type=ec2.SubnetType.PUBLIC,
                    cidr_mask=24  # 10.0.1.0/24
                )
            ],
            enable_dns_hostnames=True,
            enable_dns_support=True
        )

        # Outputs
        CfnOutput(
            self, "VpcId",
            value=self.vpc.vpc_id,
            description="VPC ID",
            export_name="StwVpcId"
        )

        CfnOutput(
            self, "PublicSubnetId",
            value=self.vpc.public_subnets[0].subnet_id,
            description="Public Subnet ID",
            export_name="StwPublicSubnetId"
        )
