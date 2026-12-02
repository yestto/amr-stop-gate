# Warehouse stopping recordings

Both recordings came from a stationary-obstacle experiment in Project 2028. The upstream request was 0.80 m/s. The baseline monitor's stop zone extended 1.05 m ahead of the lidar. The candidate zone extended 0.34 m.

The samples retain the four relevant topics from the original ROS 2 Jazzy MCAP files. Within the exported topics, serialized messages, time fields, and sequence values are preserved. The exported files contain a new MCAP container and use Zstandard compression. SHA-256 identifiers are provided below.

| Capture | Original MCAP | Example MCAP |
| --- | --- | --- |
| Baseline | `e4ae29429c148a21a291d86634375fd36331846adce0dd47891234919d794795` | `86dcb826bbba1c1bb86a41f1815b50a5f35217ce0e64e53e401a6c7d8aa67db2` |
| Candidate | `47066b94bad8d4c329472bc62fa5c70fa7a356c33e9a83ed151da2f36c6c9057` | `48ae77854cbb683b99fca72b4fd56acc169469d253019e258ab436f8dcb9741e` |

The policy and original simulation measurements are Apache-2.0. For the ROS 2 message definitions serialized in the MCAP schema records, see the project [NOTICE](../../NOTICE).
