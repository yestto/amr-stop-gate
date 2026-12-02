# Changelog

## 0.2.0

- Accept native rosbag2 MCAP directories alongside standalone MCAP files, including recordings split across multiple parts.
- Cross-check declared message counts against the MCAP contents and preserve every input file and its digest in a review.
- Support an expected policy SHA-256 when comparing and an expected result SHA-256 when verifying.
- Provide a reusable GitHub Action, a documented data contract, and Python source and wheel distributions.
- Bump the result schema to 2. Existing version 1 policies work with the new CLI. Reproduce earlier reports using the tool version shown in their result.

## 0.1.0

- Compare isolated straight-aisle stopping runs from ROS 2 MCAP, with a measured clearance verdict, HTML and JSON output, and an independently recomputable review.
