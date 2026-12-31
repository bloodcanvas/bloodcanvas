# How the interface looks

`tools/look/run.sh` draws the main states of the interface at 1280 and 900 points with fixed data and compares each with its picture in `kept/`. No window opens, no assistant and no network are used. It takes 12–25 seconds on an M4 Max at a load of 65–90 and needs `fastblood check` to have run once.

| Run | To |
|---|---|
| `run.sh` | Draw and compare. Ends with 1 when anything differs. Never writes into `kept/` |
| `run.sh keep 1280-start 900-start` | Make the last drawn pictures the kept ones. Each must be named |
| `run.sh order` | Draw the states from last to first and compare. A picture that differs depends on what was drawn before it |
| `run.sh reference [DIR]` | Compare sizes and distances with pictures of another app |
| `run.sh measure PICTURE X Y [SCALE]` | Print the box around a point, in points |
| `python3 -B test_look.py` | Test the comparison itself |

For each difference it prints the size and place of the changes and writes a picture to `.look/changed/`: pale, with a red frame around each changed place.

**Replace a kept picture only when its change was wanted.** Look at the marked picture first, and commit the new one with the change that caused it. A check that fails for another reason is a fault to repair.

- The states are listed in `states()` in `host.blood.txt`. A new one is added there and in `desk_of`.
- Two states that look alike are a fault: one of them did not open.
- A pixel counts when a colour differs by more than 6 of 255. The kept pictures have one pixel for each point.
- Fonts and rounding come from macOS. After a new version of the system all pictures may differ a little.
- Every state has a window of its own, and each width a process of its own. macOS reuses letters it has drawn, so in a shared window a state changed 20–50 pixels in small letters of later ones. Now all 30 pictures are the same, byte for byte, in either order.
- It shows the state at rest: no animations, hover, pointer or window buttons.

## A reference

To measure how close the interface is to another app, put pictures of that app into `.look/reference/`. Git ignores this folder; such pictures never go into the repository.

1. Take a picture of the whole window, 1280 or 900 points wide, and name it after our state: `1280-start.png`. The scale follows from the width in the name.
2. Beside it write `1280-start.json` with a point on the plain ground of each part, or the box `[left, top, wide, high]` where the edge can't be found by its colour:

```json
{ "start box": [640, 300], "menu": [304, 380, 180, 252] }
```

3. Run `run.sh reference`. For each part it prints theirs, ours and the difference in width, height and the distances to the four edges of the window.

The names of the parts are in `parts()` in `host.blood.txt`; `.look/now/1280-start.json` shows those that a state has. Text sizes, corners and colours are not measured.
