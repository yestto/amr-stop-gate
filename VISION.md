# Project vision

## What the project solves

After changing an autonomous mobile robot, an engineering team needs to know what changed, what the robot actually did, which requirements it met, and what still needs physical validation. AMR Stop Gate turns ROS 2 recordings, controller decisions and versioned policies into evidence that another engineer can replay and review.

Our first use case is release verification for ROS 2 and Nav2 AMRs. A baseline and candidate run under comparable conditions. The reviewer can see which component requested a stop, what command went toward the drive, what movement was measured, and what evidence is missing. The retest planner identifies affected checks and the physical results that still need sign-off.

## Current scope

The alpha supports controlled stopping reviews, goal-driven Gazebo benchmarks, versioned policy checks, telemetry coverage, replayable reports, a local browser workspace and release review records. The demonstrated results cover simulator scenarios and supplied recordings. Hardware safety protection and site sign-off remain with the qualified team responsible for the robot. [Architecture and evidence limits](docs/architecture.md)

## Roadmap

| Stage | Outcome |
| --- | --- |
| Current | A maintainer or contributor can reproduce a published PASS, BLOCK and HOLD from provided recordings. |
| Next | A design partner uses one representative route and one real robot change to compare the tool’s verdict with an independent engineering review. The pilot records time saved, missing evidence and disagreements. |
| After pilot validation | Add the ingestion, persistent artifact registry and worker capabilities that the partner’s release process needs. Expand to other robots and sites as evidence contracts are validated. |
| Later | Evaluate bounded, engineer-approved tuning proposals once the safety gates and separate held-out validation have been established. |

The broader direction is continuous reliability and assurance for Physical AI. The same release workflow can maintain requirement coverage, track development and field evidence, and reopen approval when the relevant robot, environment, configuration or policy changes. The project integrates with existing robot execution, recording and monitoring tools. [Full platform architecture](docs/physical-ai-assurance-architecture.md) · [First partner pilot](docs/first-pilot.md)
