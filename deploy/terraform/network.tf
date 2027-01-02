# Machines have public addresses, but nothing can reach them from outside: no security group lets the
# internet in. This saves a NAT gateway. The load balancer and Postgres have no public address at all.

resource "aws_vpc" "main" {
  cidr_block           = "10.0.0.0/16"
  enable_dns_hostnames = true
  tags                 = { Name = local.name }
}

# CloudFront also wants one in the VPC before it can reach a private load balancer.
resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
}

resource "aws_route_table" "machines" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
}

resource "aws_subnet" "machines" { # each pod takes an address here too
  count                   = 2
  vpc_id                  = aws_vpc.main.id
  availability_zone       = local.zones[count.index]
  cidr_block              = cidrsubnet(aws_vpc.main.cidr_block, 4, count.index)
  map_public_ip_on_launch = true
  tags                    = { Name = "${local.name}-machines" }
}

resource "aws_route_table_association" "machines" {
  count          = 2
  subnet_id      = aws_subnet.machines[count.index].id
  route_table_id = aws_route_table.machines.id
}

# Only the load balancer lives here. The control API trusts these addresses to name the caller, so
# nothing else may get one.
resource "aws_subnet" "balancer" {
  count             = 2
  vpc_id            = aws_vpc.main.id
  availability_zone = local.zones[count.index]
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 8, 64 + count.index)
  tags              = { Name = "${local.name}-balancer" }
}

resource "aws_subnet" "database" {
  count             = 2
  vpc_id            = aws_vpc.main.id
  availability_zone = local.zones[count.index]
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 8, 66 + count.index)
  tags              = { Name = "${local.name}-database" }
}
