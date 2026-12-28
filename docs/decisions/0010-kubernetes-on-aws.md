# 10. Kubernetes with Helm; AWS set up with Terraform

- **Date:** 2026-12-28
- **Decided by:** Human (project owner) asked for AWS, Kubernetes and no lock-in; the agent chose the tools
- **Status:** Accepted, not built

## Question

How do we deploy without being tied to one cloud?

## Options

| Option | Good | Bad |
|---|---|---|
| **Helm chart, plus Terraform for AWS** | The chart works on any Kubernetes | More to learn and run |
| AWS ECS | Simpler and cheaper | Only on AWS |
| One virtual machine | Cheapest | No updates without downtime |

## Decision and evidence

Only two parts know about AWS: the Terraform folder and the key-service adapter. The chart is tested on a local cluster first, which is free.

*Update, 2026-12-28, decided by the project owner:* that cluster runs on a development server, not on the laptop, which has too little memory for Docker and Kubernetes.

## What it costs us

EKS, Amazon's Kubernetes service, costs [$0.10 per hour for each cluster](https://aws.amazon.com/eks/pricing/) (checked 2026-12-28). That is about $73 a month before machines, database and load balancer. So M6 creates it for a test and then removes it.

## What would change our mind

Running cost matters more than showing Kubernetes. Then a small single-machine cluster runs the same chart.
