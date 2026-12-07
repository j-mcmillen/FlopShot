# FlopShot capture app

The program on the capture computer. It records the shots of FlopShot and shows if each capture was successful. Later it becomes the main FlopShot program.

**Status: milestone 1.** The project structure exists. The app has no functions at this time.

| Document | Contents |
| --- | --- |
| [Capture app design](../docs/capture-app-design.md) | The design |
| [Shot record format](../docs/shot-record-format.md) | How the app stores the shots |
| [Controller link](../docs/controller-link.md) | The records from the controller |

## Install (Windows)

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Open a terminal in this folder (`software\host`).
3. Do the command `uv sync`. uv installs Python 3.13 and the packages of `uv.lock` in the folder `.venv`.

## Run

    uv run flopshot --env

## Camera probe (issue #26)

The camera probe measures what the cameras can do with OpenCV on the capture computer. It does not need the controller board or the trigger cables.

### Before you start

1. Connect the two cameras to the capture computer. If possible, connect each camera directly to a USB port of the computer, not through a hub.
2. Close all the programs that can use a camera: Camera, Teams, Zoom, OBS, AMCap and the browser pages with a video call.
3. Point the cameras at a scene with the usual room light. Do not point them at a dark area or into a lamp. The probe measures the brightness of the image.
4. Do not move or cover the cameras while the probe operates.

### Run the probe

1. Open a terminal in the folder `software\host`.
2. Do the command `uv sync`.
3. Do the command `uv run flopshot-camera-probe --list`. The list shows each camera with its number, its OpenCV index for each backend, and its identification.
4. Do the command `uv run flopshot-camera-probe`.

The probe takes approximately 10 to 15 minutes for two cameras. It shows each step in the terminal. Do not use the cameras during this time.

To stop the probe before the end, push Ctrl+C one time, then wait until the probe sets the cameras back. The probe ignores Ctrl+C during this step.

| Option | Function |
| --- | --- |
| `--list` | Show the cameras and stop |
| `--camera N` | Probe camera N of the list only. Repeat the option for more cameras. |
| `--seconds S` | Measurement time for each mode (default 3 s) |
| `--out FOLDER` | Output folder (default: `camera-probe_<date>_<time>` in the current folder) |
| `--backend MSMF` | Probe one OpenCV backend only (`MSMF` or `DSHOW`). Repeat the option for more backends. |
| `--no-device-access` | Use OpenCV only for the camera controls. Use this option if the probe stops with an error from DirectShow. With this option, the probe cannot set all the camera settings back at the end (see below). |
| `--msmf-hw-transforms` | Keep the OpenCV setting for the hardware transforms of Media Foundation. The probe sets `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` because this makes the open faster. |

### What to send back

1. Find the output folder. The last line in the terminal gives its path.
2. Make a ZIP file of the folder.
3. Send the ZIP file. Also send the text of the terminal if the probe showed an error.

If the probe stops before the end, send the folder too. The probe writes `results.json` after each camera. Thus the file contains the results of each finished camera.

The folder contains these files:

| File | Contents |
| --- | --- |
| `results.json` | All the measurements |
| `summary.txt` | A summary that a person can read |
| `cameraN_<backend>_<mode>.png` | A sample image of each camera in the main modes (8-bit grey) |

### What the probe does

For each camera and for each OpenCV backend (MSMF and DSHOW), the probe:

1. Finds the cameras and their USB identification (DirectShow, Media Foundation and PnP). Two cameras of the same type have the same name. The identification is the USB serial number if the camera has one. If not, it is the USB port.
2. Makes sure that each OpenCV index opens the correct camera. It changes the brightness of the camera through OpenCV by one step, reads it through the device, and sets it back.
3. Reads the list of the modes that the camera reports.
4. Opens the camera in each mode and measures the frame rate, the interval jitter and the lost frames. The exposure is manual and fixed (2^-8 s = 3.9 ms) during these measurements. Thus the frame rate does not depend on the light.
5. Records what OpenCV gives back: the size, the data type and the channels of each frame. It tries to get the raw frame (`CAP_PROP_CONVERT_RGB` 0) and the other output formats (`CAP_PROP_FORMAT` with the FOURCC `GREY` or `YUYV`).
6. With MSMF, records the format that the camera sends in each mode (MJPG or YUY2). MSMF selects the camera format by the size and the frame rate only. Thus a request for YUY2 can give MJPG. The summary shows the format after `native`.
7. Reads the camera controls, sets the manual exposure and the gain, and measures the change of the image brightness.
8. Sets the trigger mode (datasheet section 3.1: the "Auto" box of "Focus" cleared), makes sure that the frames stop, and sets the stream mode again.

Then it opens the two cameras at the same time and measures the frame rate of each.

### The camera settings after the probe

- The probe records the settings of each camera before it starts. At the end, it sets them again. It does this also after an error or after Ctrl+C.
- With `--no-device-access`, the probe cannot read the settings before it starts. Thus it cannot set them again. At the end, it sets only the automatic exposure and the stream mode through OpenCV (DSHOW first, then MSMF). The gain stays at the last value of the gain test. If necessary, set the gain again in AMCap.
- The probe never leaves a camera in trigger mode. At the end, the "Auto" box of "Focus" is set (stream mode).
- If a camera does not give an image after the probe, disconnect the camera and connect it again. Or open AMCap, select Options, Video Capture Filter, Camera Control, and set the "Auto" box of "Focus".

## Make the example session again

    uv run python ../docs/examples/shot-record/make_example.py

## Tests and checks

    uv run pytest
    uv run ruff check
    uv run ruff format --check

GitHub Actions does the same checks on Windows for each pull request that changes this folder.

## Rules for the code

- Read the design before you change the code.
- The parts `link`, `core` and `storage` must not import Qt.
- Each pull request: Claude reviews it, then the author merges it. Justin merges the pull requests that Claude writes.
