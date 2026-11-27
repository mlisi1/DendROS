# Live /rosout

```bash
dendros rosout [-c CONFIG]... [-p]
```

`dendros rosout` shows the log of a ROS 2 system that is already running, with DendROS colors, in the same full-screen viewer as a [TUI launch](launch-tui.md). Use it when you can't start the launch yourself:

- the nodes run on another machine or in a container on the same network,
- the launch was started by a service, a script or another person,
- you're replaying a bag with `ros2 bag play` (to read a bag without playing it, use [`dendros log`](ros-logs.md#rosbags)).

```bash
dendros rosout                       # every installed config
dendros rosout -c my_bringup         # color with my_bringup's dendROS.yaml
dendros rosout -p | grep ERROR       # print instead of opening the viewer
```

<div class="term">
  <div class="term-bar">
    <div class="term-dots">
      <div class="term-dot term-dot-red"></div>
      <div class="term-dot term-dot-yellow"></div>
      <div class="term-dot term-dot-green"></div>
    </div>
    <div class="term-title">dendros rosout -c dendros_demo</div>
  </div>
  <div class="term-body-image">
  <p align="center">
<img src="../assets/images/screenshots/rosout.png" width="900" alt="dendros rosout: the dendros_demo nodes' log read live from /rosout"/>
</p>
</div>
</div>

---

## How it works

Every ROS 2 node publishes what it logs on the `/rosout` topic, as well as printing it. `dendros rosout` subscribes to that topic and turns each message back into the line a `ros2 launch` console would show: `[talker] [WARN] [<time>] [talker]: message`, with the level's usual color. That line then goes through the normal DendROS coloring: group colors and badges, keyword highlights, and the `show_timestamp` / `show_logger_name` settings.

The viewer works as in a TUI launch: scroll, copy, the `\` [console](tui-console.md) (`focus`, `level`, `grep`, `find`, `mute`, `mark`, `tee`), [remote commands](tui-remote.md) from another terminal, and [`dendros reopen`](tui-remote.md#reopen-the-last-run) afterwards. Parameter change alerts work too, if they're turned on.

The header says `-- listening on /rosout --`. The first ++ctrl+c++ stops listening and keeps everything received so far on screen (`-- stopped listening on /rosout --`), and ++q++ quits. A second ++ctrl+c++ quits right away.

The subscription is a hidden node, `_dendros_rosout_<pid>`, on your current `ROS_DOMAIN_ID`. It doesn't show up in `ros2 node list`.

---

## What's different from a launch

- **Nodes are named by their ROS node name.** `/rosout` doesn't carry the launch's process names (`[slam_node-2]`), only the node name (`slam_toolbox`), so each line is tagged with that. Configs written by [`dendros init`](dendros-init.md) list node names and match as they are. When a node's name differs from its executable (`executable='slam_node', name='slam_toolbox'`), list both, so the launch's own `process started` lines are colored too:

    ```yaml
    nodes:
      - slam_node      # the launch's process name
      - slam_toolbox   # the ROS node name, the only one /rosout and bags know
    ```

    If a config lists only executable names, DendROS falls back to the node colors saved by your last `ros2 launch`, which link each node name to its executable. A namespaced node (`/robot1/amcl`) shows as `[robot1/amcl]` and matches `amcl` in the config.
- **Only log messages.** `print()`, `std::cout`, Python tracebacks and the launch's own messages (`process started`, `process has died`) aren't on `/rosout`, so there's no crash banner.
- **Messages logged before you start aren't shown.** Only what nodes log from then on arrives.

---

## Choosing the config

Same as for [`dendros log`](ros-logs.md#choosing-the-config): `-c` takes a package name, a package directory or a `dendROS.yaml`, and can be repeated. Without `-c`, every `dendROS.yaml` installed on `AMENT_PREFIX_PATH` is merged.

## Options

| Option | Effect |
|---|---|
| `-c`, `--config CONFIG` | Config to color with (repeatable). |
| `-p`, `--print` | Print the colored lines instead of opening the viewer. This is also what happens when the output isn't a terminal or `launch_mode` is `classic`. ++ctrl+c++ stops. |

`dendros rosout` needs ROS 2 sourced (it uses `rclpy`).
