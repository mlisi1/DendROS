<p align="center">
  <img src="docs/assets/images/logo_no_bg.png" width="400" alt="DendROS"/>
</p>
<p align="center"><em>Color-coded ROS 2 output — because a wall of white text from 32 nodes is nobody's debugging tool.</em></p>

<p align="center">
  <a href="https://github.com/mlisi1/DendROS/actions/workflows/ci.yml"><img src="https://github.com/mlisi1/DendROS/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
  &nbsp;
  <a href="LICENSE"><img src="https://img.shields.io/github/license/mlisi1/DendROS" alt="License"/></a>
  &nbsp;
  <img src="https://img.shields.io/badge/ROS%202-compatible-22314E" alt="ROS 2 compatible"/>
</p>

<p align="center">
  <a href="https://mlisi1.github.io/DendROS"><strong>Documentation</strong></a>
</p>

<br>


You launched your stack. Nav2, SLAM, hardware drivers, your own nodes — all printing to the same terminal,
all the same color. By the time you find the line you were looking for, it has scrolled past.

<div align="center">
<table>
<tr>
<th>Vanilla <code>ros2 launch</code></th>
<th>With DendROS</th>
</tr>
<tr>
<td><img src="docs/assets/images/screenshots/vanilla.gif" width="380"/></td>
<td><img src="docs/assets/images/screenshots/dendros_demo.gif" width="380"/></td>
</tr>
</table>
</div>

**DendROS assigns each group of nodes its own color.** You could have localization in blue, navigation in green,
hardware in orange — defined once in a small YAML file that lives inside your package.
No launch file edits. No new ROS 2 dependencies. Packages without a config pass through completely unchanged.

And since 1.1, `ros2 launch` opens in a **full-screen viewer** where you scroll, search and filter the log while the launch keeps running.

<br clear="right"/>

## New in 1.1: TUI mode

<p align="center">
<img src="docs/assets/images/screenshots/showcase.gif" width="720" alt="DendROS TUI mode: filtering a live launch, colorized ros2 CLI, and remote commands"/>
</p>

`ros2 launch` now opens in a full-screen log viewer:

- **Scroll back and copy** — the whole run stays in the scrollback; drag with the mouse to copy. Crash and parameter alerts stay pinned in the header.
- **Filter and search with `\`** — `focus` on some nodes, filter by `level` or `grep`, `find` text and step through the matches, `mute` the noisy ones. Filters stack, and `Esc` peels them off one at a time.
- **`mark` and `tee`** — drop a timestamped marker before you poke the robot, then save exactly what you see to a file for the bug report.
- **Drive it from another terminal** — `dendros focus planner_server`, `dendros grep timeout`, … reach the running launch, so you don't have to switch panes.
- **`dendros reopen`** — closed it too early? Bring back the last run, scrollback and all.
- **`dendros log`** — open any past launch from `~/.ros/log` in the same viewer, with your colors: DendROS merges `launch.log` with every node's log file. Pick the config with `-c`. It reads the `/rosout` recorded in a rosbag too.
- **`dendros rosout`** — no launch to wrap? Watch a running system's log live from `/rosout` in the same viewer: nodes on another machine, a launch started by a service, `ros2 bag play`.

It falls back to the classic output on its own when the output is piped or redirected, so scripts and CI are not affected. Prefer the plain scrolling output? Set `launch_mode: classic`. [→ TUI Mode](https://mlisi1.github.io/DendROS/launch-tui/) · [→ Console commands](https://mlisi1.github.io/DendROS/tui-console/)

<p align="center">
<img src="docs/assets/images/screenshots/tui_combine.gif" width="700" alt="Stacking focus, level and grep filters in the TUI"/>
</p>

## Features

- ### **Color by group**
  One config file per package maps node groups to colors, badges, and display rules. Wildcards cover whole families of nodes (`nav2_*`), and keywords can be highlighted per group or package-wide.

<p align="center">
<img src="docs/assets/images/screenshots/highlight.png" width="700" alt="Group colors, badges and keyword highlighting"/>
</p>

- ### **One command to get started**
   Too lazy to look up how DendROS config works? We got you covered: `dendros init` scans your launch files and generates an initial config for you.

<p align="center">
<img src="docs/assets/images/screenshots/init_recursive_labels.png" width="700" alt="dendros init --recursive --labels"/>
</p>

- ### **The main `ros2` CLI commands, colorized**
  `ros2 node list`, `node info`, `topic list`, `service list`, `action list`, `param list` and `param describe` use the same group colors and badges, with no extra config. [→ Full list](https://mlisi1.github.io/DendROS/ros2-cli/)

<p align="center">
<img src="docs/assets/images/screenshots/topic_list_sorted.png" width="700" alt="ros2 topic list colored by publisher group"/>
</p>

- ### **Crashes, tracebacks and parameter changes**
  A banner flags crashed nodes the moment they die and lists the exit code. Python tracebacks are colored automatically. When a parameter changes at runtime, a notice shows the node, the parameter and old → new value.

<p align="center">
<img src="docs/assets/images/screenshots/crash_alert.png" width="700" alt="Crash alert banner"/>
</p>
<p align="center">
<img src="docs/assets/images/screenshots/param_alert_inverted.png" width="700" alt="Parameter change alert"/>
</p>

<img
  align="right"
  src="docs/assets/images/dendrobate.png"
  width="140"
  style="transform: scaleX(-1);">

- ### **Truly non-invasive**
  Shell-level pipe; you won't lose autocompletion or aliases for launch files, and exit codes are preserved. `dendros disable` switches DendROS off in every terminal, even for launches that are already running.

- ### **Works everywhere**
  Host install, Docker, any ROS 2 distribution.

## Install

```bash
git clone https://github.com/mlisi1/DendROS
cd DendROS && bash install.sh && source ~/.bashrc
dendros test          # check dependencies and see what colors your terminal shows
```

## Quick start
Go to the root of your bringup package (the folder with `package.xml` and `launch/`) and run ```dendros init``` to generate an initial config file listing the nodes called in the launch files (Python, XML and YAML are all supported). You can use ```--recursive``` (or ```-r```) to include nodes called by nested launch files, and ```--labels``` (or ```-l```) to get badge labels generated too.
```bash
cd ~/ros2_ws/src/my_bringup
dendros init          # scan your launch files → write config/dendROS.yaml
```

Edit the colors in the generated config, then build and launch as usual:

```bash
colcon build --packages-select my_bringup
source install/setup.bash
ros2 launch my_bringup main.launch.py
```

The launch opens in the viewer: press `\` to filter and search, `Ctrl-C` to stop the launch, `q` to close.

Something not colored? `DENDROS_DEBUG=1 ros2 launch …` prints which config DendROS found. See the [step-by-step walkthrough](https://mlisi1.github.io/DendROS/quickstart/) and [Troubleshooting](https://mlisi1.github.io/DendROS/troubleshooting/).

## Global settings

If you want to customize the global configs, `dendros config` opens an interactive TUI to tune defaults across all your packages, grouped into tabs (`Tab`/`h`/`l` to switch, arrow keys to navigate a tab's fields and change the selected option). See the [full keyboard reference](https://mlisi1.github.io/DendROS/global-config/#keyboard-reference).

<p align="center">
  <img src="docs/assets/images/screenshots/dendros_config.png" width="780" alt="dendros config TUI"/>
</p>

## License

MIT — see [LICENSE](LICENSE).
