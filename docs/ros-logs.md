# ROS Logs

```bash
dendros log [N | run_dir | file] [-c CONFIG]... [-p] [-l]
```

`dendros log` opens a ROS 2 log from `~/.ros/log`, or the log recorded in a rosbag, with DendROS colors. It uses the same read-only viewer as [`dendros reopen`](tui-remote.md#reopen-the-last-run), so `find`, `grep`, `focus`, `level`, `mute` and `tee` work as usual. Unlike `dendros reopen`, it can open any past launch, including classic-mode runs and runs started from other terminals or machines.

```bash
dendros log                          # the latest launch
dendros log 3                        # the third most recent launch
dendros log -l                       # list recent launches, to pick N
dendros log -c my_bringup            # color with my_bringup's dendROS.yaml
dendros log -p | less -R             # print instead of opening the viewer
dendros log ~/bags/test_run          # the /rosout messages recorded in a bag
```

<div class="term">
  <div class="term-bar">
    <div class="term-dots">
      <div class="term-dot term-dot-red"></div>
      <div class="term-dot term-dot-yellow"></div>
      <div class="term-dot term-dot-green"></div>
    </div>
    <div class="term-title">dendros log -c dendros_demo</div>
  </div>
  <div class="term-body-image">
  <p align="center">
<img src="../assets/images/screenshots/ros_logs.png" width="900" alt="dendros log: a finished dendros_demo launch rebuilt from ~/.ros/log, with the crash banner computed from the log"/>
</p>
</div>
</div>

---

## What it shows

When ROS 2 runs a launch, it spreads the log over several files:

- `~/.ros/log/<date>-<host>-<pid>/launch.log` holds the launch's own messages: `process started`, `process has died` and so on.
- Each node writes its log messages to its own file, `~/.ros/log/<node>_<pid>_<time>.log`, without the `[talker-1]` prefix or any color.

`dendros log` puts a launch back together. It finds every node file the launch started, matching them through the `process started with pid [...]` lines. It then merges all lines by timestamp, puts back the `[talker-1]` prefix and the severity colors, and colors the result as a live `ros2 launch` would. The crash banner is computed from the log: nodes that died and weren't restarted are shown in the header, as in the capture above. Deaths after a ++ctrl+c++ are ignored, as in a live run.

The header also shows the launch time and how many node files were found, for example `-- log: run 2026-11-25 15:56:46, 4/4 node logs --`. Next to a long crash banner it only fits in a wide terminal. With `-p` the same line goes to stderr, so it isn't part of the printed log.

!!! note "Only log messages are in the files"
    Node files hold what nodes log through ROS (`RCLCPP_INFO`, `get_logger().info()`, ...). Plain `print()` / `std::cout` output only reaches the terminal, so it isn't there, unless the launch used `output='log'` or `output='both'`. In that case it's in `launch.log` and shows up too.

### Which log is opened

| Argument | Opens |
|---|---|
| *(none)* | The latest launch. |
| `N` | The N-th most recent launch (`1` = the latest). See `dendros log -l`. |
| A run directory, or its `launch.log` | That launch. |
| A rosbag (its directory, or an `.mcap` / `.db3` file) | The bag's `/rosout` messages. See [Rosbags](#rosbags). |
| A node log file (`talker_1234_....log`) | Only that file, each line prefixed with its logger name. |
| Any other file | That file, colored line by line. |

The log directory is `$ROS_LOG_DIR`, else `$ROS_HOME/log`, else `~/.ros/log`, the same lookup ROS 2 uses.

---

## Rosbags

When a bag recorded the `/rosout` topic (`ros2 bag record -a`, or `/rosout` listed explicitly), `dendros log` reads the nodes' log straight from the bag, without playing it back:

```bash
dendros log ~/bags/test_run -c my_bringup
```

Each message is shown as a `ros2 launch` console would have shown it, tagged with the node's name, in recorded order. The header says how many messages were read, for example `-- log: bag test_run, 1250 /rosout messages --`. Reading a bag needs ROS 2 sourced (`rosbag2_py`).

As with [live /rosout](rosout.md#whats-different-from-a-launch), lines are tagged by ROS node name rather than launch process name. Only log messages are there: no `print()` output, no `process has died` lines and no crash banner.

---

## Choosing the config

The log doesn't record which package was launched, so DendROS can't find its config on its own. Without `-c`, every `dendROS.yaml` installed on `AMENT_PREFIX_PATH` is merged, which colors most launches correctly.

To use a specific config, pass `-c`:

| `-c` value | Config used |
|---|---|
| `my_bringup` | The installed package's `share/my_bringup/config/dendROS.yaml`. |
| `~/ws/src/my_bringup` | A package directory: its `config/dendROS.yaml`. |
| `./other.yaml` | That file. |

`-c` can be given several times. The first config wins when two of them color the same node, and only the first config's `defaults:` apply. A config that can't be found or read is an error, so a typo can't fall back silently to uncolored output.

---

## Options

| Option | Effect |
|---|---|
| `-c`, `--config CONFIG` | Config to color with (repeatable, see above). |
| `-p`, `--print` | Print the colored log instead of opening the viewer. This is also what happens when the output isn't a terminal or `launch_mode` is `classic`. |
| `-l`, `--list` | List the 20 most recent launches, with their nodes. |
