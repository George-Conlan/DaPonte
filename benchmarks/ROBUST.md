# ROBUST: the physics and geometry bugs

[ROBUST](https://github.com/robust-rosin/robust) is a published dataset of 221 bugs from ROS robot software, each with its report and fix (Timperley et al., *ROBUST: 221 Bugs in the Robot Operating System*). It was chosen by others, not for Da Ponte. This page takes every bug it files under calculations, robot models, transformations, constants or data types (35 of the 221) and asks of each: is it the kind of mistake a checker could catch from the program alone?

**6 of the 35 are.** Each is rewritten as a fixture in [field/](field/), with a corrected twin, the same mistake in plain Python and in Python with pint. **Da Ponte catches or prevents all 6; plain Python and Python with pint catch none** (pint has units but no frames, no clock readings and no difference between a point and a vector). Two of the 6, the rounded pi, were missed until the warning `ANGLE_NEAR_PI` was added for them (item 192c); that is said plainly so that 6 of 6 is not read as 6 of 6 found unaided.

The other 29 are out of reach for any checker that only reads the program: wrong logic that is well typed, a measured value written wrongly, a file or build problem, or Python's own dynamic typing. They are listed so that nothing is hidden. One detail from checking: the report of motoman 9bf25ea says the rounded pi turned the tool frame by 3 degrees; 3.1416 rad differs from pi by 0.0004 degrees, so the report's figure does not match the arithmetic.

| Project | Commit | Bug | Kind | Da Ponte |
|---|---|---|---|---|
| universal_robot | [`b3c2c21`](https://github.com/robust-rosin/robust/tree/master/universal_robot/b3c2c21) | Robot jumps to the first point of the new trajectory | in scope | [f10](field/f10_trajectory_absolute_time.dp): caught (a clock reading is a `Timestamp`, not a `Time`) |
| mavros | [`248cb38`](https://github.com/robust-rosin/robust/tree/master/mavros/248cb38) | Missing ENU->NED frame conversion in send_attitude_target | in scope | [f11](field/f11_attitude_enu_not_ned.dp): caught (the transform's frames are in its type) |
| mavros | [`b96bf67`](https://github.com/robust-rosin/robust/tree/master/mavros/b96bf67) | Incorrect orientation (wrong frame) passed to set_attitude_target | in scope | [f12](field/f12_converted_orientation_unused.dp): caught |
| geometry2 | [`860b866`](https://github.com/robust-rosin/robust/tree/master/geometry2/860b866) | Wrong vector translation | in scope | [f13](field/f13_vector_translated.dp): prevented (a vector only rotates) |
| motoman | [`2d42582`](https://github.com/robust-rosin/robust/tree/master/motoman/2d42582) | Incorrect values for joint limits in sia20d package | in scope | [f14](field/f14_joint_limit_rounded_pi.dp): caught by `ANGLE_NEAR_PI`, added for it |
| motoman | [`9bf25ea`](https://github.com/robust-rosin/robust/tree/master/motoman/9bf25ea) | Incorrect values for frame transform between two robot links | in scope | [f15](field/f15_tool_frame_rounded_pi.dp): caught by `ANGLE_NEAR_PI` |
| geometry2 | [`439e235`](https://github.com/robust-rosin/robust/tree/master/geometry2/439e235) | A geometrical calculation error | logic | signs swapped inside a quaternion formula; both versions are well typed |
| kobuki | [`e964bbb`](https://github.com/robust-rosin/robust/tree/master/kobuki/e964bbb) | Calculation Error Inverts Turning Direction | logic | a wrong branch in the speed conversion |
| kobuki | [`af7946f`](https://github.com/robust-rosin/robust/tree/master/kobuki/af7946f) | Incorrect Motion for Certain Values | logic | a wrong branch in the speed conversion |
| kobuki | [`2f647af`](https://github.com/robust-rosin/robust/tree/master/kobuki/2f647af) | Odometry Could Not Be Reset | logic | an offset kept in another node |
| kobuki | [`ad906f0`](https://github.com/robust-rosin/robust/tree/master/kobuki/ad906f0) | Robot With Lack of Acceleration Smoothing | logic | a missing feature |
| kobuki | [`9397c6b`](https://github.com/robust-rosin/robust/tree/master/kobuki/9397c6b) | Misaligned or Overflowed Buffer | logic | a buffer index |
| mavros | [`1a746c3`](https://github.com/robust-rosin/robust/tree/master/mavros/1a746c3) | Arithmetic error in reporting of TCP I/O statistics | logic | a counter added to the wrong total |
| kobuki | [`1c141a5`](https://github.com/robust-rosin/robust/tree/master/kobuki/1c141a5) | Unexpected Movement Due to Wrong Calculation | datatype | velocities truncated to a 16-bit integer; Da Ponte has no implicit narrowing, but no fixture is written, so it is not counted |
| geometry2 | [`cec6208`](https://github.com/robust-rosin/robust/tree/master/geometry2/cec6208) | Incorrect cast of a tuple value to Boolean | datatype | Python's dynamic typing, not physics |
| geometry2 | [`e4466f0`](https://github.com/robust-rosin/robust/tree/master/geometry2/e4466f0) | Failed conversion of number to string due to dynamic types | datatype | Python's dynamic typing, not physics |
| mavros | [`2998e9f`](https://github.com/robust-rosin/robust/tree/master/mavros/2998e9f) | Incorrect string length | datatype | strings |
| mavros | [`a67d81d`](https://github.com/robust-rosin/robust/tree/master/mavros/a67d81d) | Missing type conversion in u8->hex conversion | datatype | text formatting |
| mavros | [`ff581a0`](https://github.com/robust-rosin/robust/tree/master/mavros/ff581a0) | Incorrect parameter names used to fetch values | configuration | parameter names |
| kobuki | [`d9aa656`](https://github.com/robust-rosin/robust/tree/master/kobuki/d9aa656) | The inactivity Timeout Was Too Long | data value | 2 s is a legal time; the right value is a design choice |
| kobuki | [`0416c81`](https://github.com/robust-rosin/robust/tree/master/kobuki/0416c81) | Robot Getting Stuck When Auto-docking | data value | hard-coded speeds too low for a heavy robot |
| kobuki | [`493e3f9`](https://github.com/robust-rosin/robust/tree/master/kobuki/493e3f9) | Wrong Inertia and Center of Mass in Robot Description | data value | a measured value written wrongly; Da Ponte computes mass and centre of mass from the CAD when the robot is modelled in it, which this was not |
| motoman | [`1ec8ca1`](https://github.com/robust-rosin/robust/tree/master/motoman/1ec8ca1) | Wrong transform in MH5 | data value | a link offset that differs from the robot |
| universal_robot | [`21b86f6`](https://github.com/robust-rosin/robust/tree/master/universal_robot/21b86f6) | Specifications of dimensions of a robot arm are not reflecting real dimensions | data value | dimensions that differ from the manufacturer's |
| universal_robot | [`18ffa89`](https://github.com/robust-rosin/robust/tree/master/universal_robot/18ffa89) | An error in physical robot specification | data value | the wrong wrist referenced |
| universal_robot | [`89145c4`](https://github.com/robust-rosin/robust/tree/master/universal_robot/89145c4) | Self-collisions break planning when full joint space is used | data value | collision geometry |
| other | [`22e4e4f`](https://github.com/robust-rosin/robust/tree/master/other/22e4e4f) | Image from the Kinect v2 is flipped | data value | a camera driver's image orientation |
| motoman | [`0829607`](https://github.com/robust-rosin/robust/tree/master/motoman/0829607) | SDA10f model meshes are malformed | build or file | mesh files |
| motoman | [`eadbcb8`](https://github.com/robust-rosin/robust/tree/master/motoman/eadbcb8) | ASCII STL file beginning with characters "solid" | build or file | an STL reader |
| motoman | [`6a7a506`](https://github.com/robust-rosin/robust/tree/master/motoman/6a7a506) | Deprecated reference to files in sia5d package | build or file | file paths |
| motoman | [`90a9464`](https://github.com/robust-rosin/robust/tree/master/motoman/90a9464) | SDA10f incorrect macro usage in top-level xacro | build or file | xacro macros |
| kobuki | [`4ea5ea7`](https://github.com/robust-rosin/robust/tree/master/kobuki/4ea5ea7) | Robot Model Viewer Fails to Display Model | build or file | xacro not instantiated |
| turtlebot | [`9299530`](https://github.com/robust-rosin/robust/tree/master/turtlebot/9299530) | Update Breaks Robot Visualization | build or file | a package update |
| universal_robot | [`fa64ec6`](https://github.com/robust-rosin/robust/tree/master/universal_robot/fa64ec6) | xacro namespace warnings | build or file | xacro namespaces |
| motoman | [`292b5cc`](https://github.com/robust-rosin/robust/tree/master/motoman/292b5cc) | Incorrect response from FS100 to a control request | protocol | a controller's message handling |
