FROM ros:jazzy-ros-base-noble
RUN apt-get update && apt-get install -y --no-install-recommends \
    ros-jazzy-nav2-collision-monitor ros-jazzy-ros-gz ros-jazzy-rosbag2-storage-mcap \
    libgl1-mesa-dri xvfb xauth && rm -rf /var/lib/apt/lists/*
