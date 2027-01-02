# FlopShot capture app

The program on the capture computer. It records the shots of FlopShot and shows if each capture was successful. Later it becomes the main FlopShot program.

**Status (29 December 2026): the code of milestones 1 to 4 and 6 of the capture app is on the main branch; the tests with the board (milestone 5) are in progress.** The owner operates the app with the timing and strobe board (rev N) and two 0C45:636D cameras. On 29 December 2026, the app recorded 13 real chip shots with firmware 0.13.0. The analysis did not give a ball speed for a real shot yet (issues #523 and #562). The first use of the camera calibration at the bench failed (issue #541). No version is released. The link to the controller, the simulated controller, the link check tool, the camera probe, the camera service, the storage of the records and the core of the capture exist. The tool `flopshot-record` records a session without windows. The app `flopshot` has the main window (with the pages Play, Setup and Settings), the arm functions, the tee watcher and the shot browser. The vision tools exist too: synthetic sessions and shot sets, the benchmark (also the benchmarks of Vision 4 and Vision 8), the analysis of a recorded session (`flopshot-analyse`), the comparison report (`flopshot-compare`), the comparison with the data of a second launch monitor (`flopshot-compare-reference`), the triage report (`flopshot-triage`), the test bench of the radar club detectors (`flopshot-radar-bench`) and the send of a session to OpenGolfSim (`flopshot-opengolfsim-send`). The camera calibration (`flopshot-calibrate` and the page `Camera calibration` of the app), the labelling view of the shot browser and the firmware update (`flopshot-firmware-update` and the section "Firmware" of the page `Settings`) exist too. The app analyses each shot after the capture and writes `analysis.json` into the record (the live analysis, issue #90). It writes a log file, and it can make a problem report.

| Document | Contents |
| --- | --- |
| [Capture app design](../docs/capture-app-design.md) | The design |
| [Shot record format](../docs/shot-record-format.md) | How the app stores the shots |
| [Controller link](../docs/controller-link.md) | The records from the controller |
| [Compatibility table](../docs/compatibility.md) | The app, firmware, protocol and format versions that operate together |
| [Changelog](CHANGELOG.md) | The changes of each version |

## Install (Windows)

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Open a terminal in this folder (`software\host`).
3. Do the command `uv sync`. uv installs Python 3.13 and the packages of `uv.lock` in the folder `.venv`.
4. Optional: the VLM labeller (vision plan, Vision 10) with the Claude API or the Gemini API needs the SDKs. Do the command `uv sync --extra vlm`. The command line backends (Claude Code, Gemini CLI) need no package, but the tool must be installed and logged in. Put an API key only in an environment variable (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `GOOGLE_API_KEY`), never in a file of the app.

5. Optional: build the compiled kernels and the compiled reader of the stream cameras, see the next two sections (one command). Without them the app uses more processor time.

### The compiled kernels

A few parts of the ball detector use most of the processor time of the analysis: the removal of the lens distortion, the light on a sphere, and in stream mode the fit of the dim ball images and the circles through their edge pixels. The folder `native` has these parts in Rust. The results have the same bits as the results of the NumPy code of the app, thus the library changes only the time ([vision design](../docs/vision-design.md), section 7.3, "The compiled kernels").

- **A release for Windows** (`...-win_amd64.whl`) contains the library. There is nothing to do.
- **The source code** (`uv sync`) has no library. To build it, install [Rust](https://rustup.rs) (on Windows also the C++ build tools that its installer asks for), stop the app, and do this command in this folder. Do it again after each change of the folder `native`:

      uv run python native/build_library.py

  The command writes the library to `src/flopshot` and its other files to `native/target`. Git ignores the two. To use NumPy again, set the environment variable `FLOPSHOT_NATIVE=0`. If you only delete `src/flopshot/_flopshot_native.dll` (Linux: `.elf`), a source checkout uses the copy in the store of the user (see "A second checkout" below): to remove the library, delete also the folder of the store.

  **Windows without the C++ build tools.** The usual Rust for Windows (`stable-x86_64-pc-windows-msvc`) needs the linker of the C++ build tools of Microsoft. Without them the command stops with ``linking with `link.exe` failed``. The installation of these tools is large and can need the rights of an administrator. The GNU variant of Rust has its own linker and needs no other program and no such rights:

      rustup toolchain install stable-x86_64-pc-windows-gnu --profile minimal
      rustup default stable-x86_64-pc-windows-gnu

  Then do the build command again. To use the GNU variant for one command only, set the environment variable `RUSTUP_TOOLCHAIN` to `stable-x86_64-pc-windows-gnu`. The tests of `tests/test_native.py` must pass with the library (with `FLOPSHOT_TEST_NATIVE=require`, see below): the results are then the same bits. A library from the GNU variant uses the C runtime of Windows and is for this computer; a release is built with the usual variant. The profile `minimal` has no documents of Rust: the installation of these documents (many small files) can take a very long time on Windows.
- **Without the library**, or if its version does not agree with the app, the app uses NumPy.
- **An old library** in the source code: the library contains a hash of its Rust sources, and the app compares it with the files of the folder `native`. If they are different, the app uses NumPy, and `flopshot --env` and the log file tell the command of the build. An installed wheel has no sources, thus it has no such check.
- **A second checkout** (for example a git worktree) has no library in its folder. The build command also puts a copy into a store of the user: `%LOCALAPPDATA%\FlopShot\native` (Linux: `~/.cache/flopshot/native`, or the folder `flopshot/native` in `XDG_CACHE_HOME`). A checkout without its own library, or with an old one, uses the library of the store that was built from the same Rust sources and the same NumPy code. If the store has none, the checkout uses NumPy: the app and the tests never start a build. An installed wheel does not use the store.
  - `uv run python native/build_library.py --share` puts the library of this checkout into the store without a build. It refuses a library from other sources, also one that was built before the store existed: do the full command one time.
  - The environment variable `FLOPSHOT_NATIVE_STORE` gives a different folder, or `off`: no store.
  - The build removes old versions: the 8 versions that were used last stay, and each version that was used in the last day. You can delete the folder when no program uses a library in it.
  - On Linux and macOS, the app does not use the store if a different user owns it or can write to it.

`flopshot --env` shows which one is active, and each start of the analysis writes it to the log file. The environment variable `FLOPSHOT_NATIVE=0` makes the app use NumPy.

`uv build` builds the library if cargo is there. The wheel is then only for the system of the build (for example `py3-none-win_amd64`). The environment variable `FLOPSHOT_BUILD_NATIVE` changes this: `off` makes the wheel for each system (`py3-none-any`) without the library, and `require` makes a build without the library fail. The default is `auto`.

For a change of the kernels: the NumPy code is the reference. Change the two together. If a function of the library, an argument or a result changes, also increase `ABI` in `native/src/lib.rs` and in `src/flopshot/native.py`. Then run:

    uv run python native/build_library.py
    uv run pytest tests/test_native.py
    cd native
    cargo test --release
    cargo clippy --all-targets
    cargo fmt --check

**After a change of only the NumPy code** of these parts (`undistort` in `src/flopshot/analysis/geometry.py`, `_shade_pixels` with the functions and the constants that only it uses in `src/flopshot/analysis/detect/shading.py`, and `minimise` and `edge_circle` with their functions and constants in `src/flopshot/analysis/detect/dimfit.py`, and `ARC_BINS` and `FIT_TOLERANCES_PX` in `clublight.py`), the app does not use the library: the library also contains a hash of this NumPy code (the list is `REFERENCE` in `src/flopshot/native_sources.py`). This is the same for the library in the package folder and for the one in the store. The app then uses the new NumPy code, `flopshot --env` tells the reason, and other checkouts continue to use their library. Each change of the text counts, also of a comment in these functions, of a decorator, and a second definition of the same name in the file.

- If the results do not change, build the library again.
- If the results change, run `uv run pytest tests/test_native.py`: it uses the library of the old NumPy code, and it fails while the two are different (it skips the tests of the loading until the next build). Make the same change in Rust and build the library again. **A build after a change of only the NumPy code removes the protection for this checkout:** the new library has the new hash and the old calculation. The build command shows a note if it finds this. Until the Rust code is correct, set `FLOPSHOT_NATIVE=0` to use the NumPy code.
- If you do not know Rust, tell it in the pull request: do not merge the change of only one of the two.

`tests/test_native.py` compares the library with the NumPy code bit for bit. They use the library of the package folder or of the store; without a library they are skipped, and with `FLOPSHOT_TEST_NATIVE=require` they fail. All the other tests use the code that the app would use, thus also the library of the store. The tests of the loading and of the store do not read or write the store of the user. The workflow "Capture app checks" builds the library on Windows and runs them in the job "Compiled kernels". The tests of its other jobs use NumPy: nobody builds a library there, and the store is empty.

### The compiled reader of the stream cameras

In stream mode the app can read the cameras with its own reader (issue #603): the folder `native/capture` has it in Rust. It uses Media Foundation of Windows, gives the JPEG bytes that the camera sent, and decodes nothing. A callback of Windows puts each frame in a queue of the library, thus a pause of Python loses no frame until the queue is full (256 frames, 2 s). The thread of the camera takes all the frames that wait in one call: it needs the interpreter lock only one time for them (issue #675). It is only for Windows, and it is optional: without it the app uses DirectShow. The Python side is `src/flopshot/cameras/capture_lib.py`.

- **A release for Windows** (`...-win_amd64.whl`) contains it.
- **The source code**: the command of the section before builds it together with the kernels, with the same Rust (also the GNU variant). A fault of one of the two builds does not stop the other; the command names it and has the exit code 1. To build only one: `--only capture` or `--only kernels`. Do the command again after each change of `native/capture`.

      uv run python native/build_library.py --only capture

  This crate has dependencies (the package `windows` of Microsoft for Rust): the first build needs the network. `native/capture/Cargo.lock` has their versions and hashes. The version of `windows` is fixed at 0.58: 0.62 does not build with the GNU variant.
- **An old library, a second checkout and the store of the user** are as for the kernels: the library has the hash of its sources (with `Cargo.lock`), the app does not use one from other sources, and the store holds a copy for the other checkouts.
- `flopshot --env` tells if the library is there, and if not, the reason. The environment variable `FLOPSHOT_CAPTURE_LIBRARY=0` switches it off. `FLOPSHOT_BUILD_NATIVE` of `uv build` applies to the two libraries.
- **Lost frames.** The log of the app tells how many of the lost frames the app read too late (the queue was full). The other ones were lost before the reader: Windows, the USB or the camera. For those, `FLOPSHOT_CAPTURE_MMCSS=1` is a trial: the threads of Windows that bring the frames then have the scheduler class "Capture". No measurement with real cameras shows a result yet.
- **A check with real cameras** (close the app first). The first command shows the links of the cameras and opens none of them. The second one reads the cameras and shows the frames, the lost frames, the processor time of the process and the time of the stop. It changes no camera setting.

      uv run python -m flopshot.cameras.capture_check --list
      uv run python -m flopshot.cameras.capture_check --link "<link>" --link "<link>" --seconds 20

For a change of the reader: if a function of the library, an argument or a result changes, also increase `ABI` in `native/capture/src/lib.rs` and in `src/flopshot/cameras/capture_lib.py`. Then run:

    uv run python native/build_library.py --only capture
    uv run pytest tests/test_capture_lib.py
    cd native/capture
    cargo test --release
    cargo clippy --all-targets
    cargo fmt

The tests open no camera: a video file is in the place of the camera. The tests that need the library are skipped without it, and with `FLOPSHOT_TEST_NATIVE=require` they fail. The job "Compiled kernels" of the workflow "Capture app checks" builds the library and runs them. They do not find a fault in the three steps of the stop that only a camera needs (the start of `native/capture/src/reader.rs` names them): after a change of the stop, do the check with real cameras.

### Install from a release

A release has the built app for a computer without the source code. The steps above are for the work on the code. **No release exists yet.**

A release on [the page "Releases"](https://github.com/j-mcmillen/flopshot/releases) has the tag `app-v<version>` and these files:

| File | Contents |
| --- | --- |
| `flopshot-<version>-py3-none-win_amd64.whl` | The app (the wheel) for Windows on an x64 processor, with the compiled kernels and the compiled reader of the stream cameras |
| `flopshot-<version>-py3-none-any.whl` | The app for each other system, without the compiled libraries. The results are the same. |
| `flopshot-<version>-requirements.txt` | The exact versions and the hashes of the packages that the app needs, from `uv.lock` |
| `flopshot-<version>-SHA256SUMS.txt` | The SHA-256 checksums of the other files |
| `flopshot-<version>.tar.gz` | The source distribution. It is not necessary for the installation. |

1. Download the wheel for Windows, the requirements file and the file of the checksums into one folder. On a computer with a different system or processor, use the wheel `py3-none-any` in each step. Open PowerShell in that folder. The example is version 0.1.0.
2. Compare the checksums of the two files that you install. Each command must show `True`. Do not install a file if the result is `False`.

    ```powershell
    foreach ($f in "flopshot-0.1.0-py3-none-win_amd64.whl", "flopshot-0.1.0-requirements.txt") {
        (Select-String -SimpleMatch $f .\flopshot-0.1.0-SHA256SUMS.txt).Line.Split(' ')[0] -eq (Get-FileHash $f).Hash
    }
    ```

3. Install the packages, then the app, in a new environment. The folder `flopshot-app` is an example: select a folder that stays there. With [Python 3.13](https://www.python.org/downloads/) (64-bit):

    ```powershell
    py -3.13 -m venv flopshot-app
    .\flopshot-app\Scripts\python -m pip install --require-hashes -r flopshot-0.1.0-requirements.txt
    .\flopshot-app\Scripts\python -m pip install --no-deps flopshot-0.1.0-py3-none-win_amd64.whl
    ```

    Or with uv, which also installs Python 3.13:

    ```powershell
    uv venv --python 3.13 flopshot-app
    uv pip install --python flopshot-app --require-hashes -r flopshot-0.1.0-requirements.txt
    uv pip install --python flopshot-app --no-deps flopshot-0.1.0-py3-none-win_amd64.whl
    ```

4. Do the command `.\flopshot-app\Scripts\flopshot --version`. It must show the version of the release.
5. Start the app without hardware: `.\flopshot-app\Scripts\flopshot --sim`. All the commands of this document are in the folder `flopshot-app\Scripts`: use `.\flopshot-app\Scripts\flopshot-record` in place of `uv run flopshot-record`.
6. Optional: the VLM labeller with the Claude API or the Gemini API needs the SDKs. Install them in the same environment (`uv sync --extra vlm` operates only with the source code). These packages are not in the requirements file of the release: their versions are not fixed and pip does not compare their hashes with a list.

    ```powershell
    .\flopshot-app\Scripts\python -m pip install "anthropic>=0.80" "google-genai>=1.30"
    ```

    With uv: `uv pip install --python flopshot-app "anthropic>=0.80" "google-genai>=1.30"`.

For a new version, make a new environment with the same steps. The sessions and the settings are not in the environment: they stay.

## Run the app

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU OPERATE THE STROBE FROM THE APP.**

The command `flopshot` opens the main window of the capture app. The window shows the state of the controller and the cameras, the verdict of each record, the images, the checks and the radar data. The design is in [the capture app design](../docs/capture-app-design.md), sections 8 to 12.

Open a terminal in the folder `software\host`. With the simulated controller and two test cameras (no hardware), do the command:

    uv run flopshot --sim

With the controller board, do the command (use your port name):

    uv run flopshot --port COM5

Without `--sim`, `--port` and `--tcp`, the app first shows the connection page. Select the controller and the cameras there. The app stores the selection and shows it again at the next start:

    uv run flopshot

To find which camera is A and which is B, set "Show the live images" on the page. If they are the wrong way round, push "Exchange A and B". The page closes the cameras before the main window opens. If you close the connection page, the app stops and no session starts.

If you give `--camera-a`, `--camera-b` or `--camera-mode`, the page shows the value of the option with the text "from the option ...", and you cannot change that field. "Exchange A and B" is then off if a camera is given. With `--no-cameras`, the cameras part of the page is off.

1. The window "Start a session" opens. Type the session name. Select the current player, the current club, the ball type and the mode (section "Capture mode and the reference data"). The fields have the values of the last start. "More..." shows the club list, the players, the notes and the settings of the reference data. The keys 1 to 9 and 0 select the first 10 clubs of the club list.
2. Push "Start the session" (or Enter). The app connects to the controller and the cameras. The top bar shows the result.
   If the tab `Setup` shows "to do" or "problem", click it. The page `Setup` shows each step, its state and a button for it.
3. The app does not arm the strobe at the start. To arm the strobe, push R (or the button "R  Ready"). The strobe stays armed for the arm time (default 300 s). Push R again to start the arm time again. While the strobe is armed, each other key and button of the main window, but not Stop, also starts the arm time again (firmware 0.7.0 or later). With older firmware, only R and the Ready button do this. After each real shot, the app extends the arm time, for a maximum of `auto_limit_s` after the last key or button that started the arm time again (controller setting, default 3600 s).
4. To disarm the strobe, push Esc (or the button "Esc  Stop").

With `--sim`, the simulated controller gives a shot each 15 s (`--every`) while it is armed. The simulated controller is not the firmware.

With `--sim --play <session folder>`, the simulated controller plays the records of a synthetic session as live shots (section "Play a synthetic session").

### Start with no terminal (Windows)

The command `flopshot-app` starts the same app with the same options as `flopshot`, but it opens no console window. `uv sync` makes it as the file `.venv\Scripts\flopshot-app.exe` in the folder `software\host`.

To make a shortcut on the desktop:

1. Do the installation (section "Install (Windows)"). Do `uv sync` again if your installation does not have the file.
2. In the File Explorer, open the folder `software\host\.venv\Scripts`.
3. Click `flopshot-app.exe` with the right mouse button (Windows 11: then select "Show more options"). Select "Send to", then "Desktop (create shortcut)".
4. Optional: to always start with the same options, click the shortcut with the right mouse button and select "Properties". Put a space and the options at the end of the field "Target", after the closing quotation mark if there is one. Example: `...\flopshot-app.exe --sim`.

If you move the folder of the repository, do `uv sync` and make the shortcut again.

- If the app cannot start (for example, an option is not correct), a message window shows the reason. The button "Show Details..." shows the last text of the app. Send this text with a bug report.
- `--version`, `--env` and `--help` show their text in a message window.
- The log lines of the app are not visible, but the app writes them into the log file (section "The log file"). To see them while the app operates, start the app with `flopshot` in a terminal.
- To end the app, close its main window. Do not stop it with the Task Manager while a session is open: the app cannot send `stop`, and the strobe stays armed until the end of its arm time.
- Do not start it with `uv run flopshot-app`: then `uv` stays open in the terminal, and a close of the terminal can stop the app. Use the shortcut or the file.

### Main window

| Part | Contents |
| --- | --- |
| Hit state | At the left of the top bar: one large word that tells if a hit is recorded now, and the next action. "TEE READY" (green): hit the ball. "NOT READY" (orange): do the action below the word. The other words: FAULT, NOT CONNECTED, SHOT, RESULT, MISSED, NOT CALIBRATED and TEE NOT WATCHED (the strobe is armed, but the app does not know if a ball is on the tee). NO TEE IMAGE (violet) tells that a trigger starts a shot, but that the app has no new image of the tee. A result shows for 8 s, or until a ball is on the tee. A button can open the window for a new session, or show the step on the page `Setup`. It never arms the strobe. "Hit heard, but no shot recorded: ..." tells that the closed ball gate blocked a trigger, with the reason. If it was a real hit, push M or the button "M  Record it as a missed shot" at once: the record has only the last 10 s of the radar data, thus the button goes away after 8 s. It can also be a practice swing. After "Watch flash not seen" or "No watch frames", do the checks of the text, then push R. |
| Connections | In the middle of the top bar: the controller (with the firmware version), camera A and camera B (with the mode), the free disk space, the calibration and the link to OpenGolfSim (OGS, section "OpenGolfSim in the app"). The button "Connect" shows only for a device that is not connected. The menu "Connection" always has the command. The controller shows in red as "START FAILURE" (with the parts that did not start), "NO ANSWER" or "DISCONNECTED". The calibration shows for example "Cal ok", "No cam cal", "No sess cal" or "UNIT MOVED": click it to show the page `Camera calibration` when the camera calibration is missing or has a problem, else the page `Session calibration`. |
| Safety block | At the right of the top bar: the arm state with the time that remains (also as a bar), the time that remains for automatic extensions ("auto 41 min"), and the buttons Ready and Stop. If the link is lost while the strobe is armed or possibly armed, a line tells that the app cannot stop the strobe. |
| Tab bar | Below the top bar: the pages `Play`, `Setup` and `Settings`, and a mark that tells how many necessary steps of the setup are "to do" or have a "problem". At the right: the session name, the mode ("Capture mode" or "OpenGolfSim mode") and the button `Session` with a menu (start, end, new session with the same values, mode). |
| Calibration warning | Only when the calibration is not complete and the OpenGolfSim output is on: the state and the reason (section "Live analysis"). It shows on each page. |
| Page `Setup` | The 8 steps before the first hit: connection, camera pictures, focus, camera calibration, tee zones, tee watcher, session calibration and OpenGolfSim. Each row has a state ("done", "to do", "problem", "optional" or "not known"), a text and a button. "Done, check it" for the tee zones: the app kept the zones of the last session. Look at the circle in the pictures. At the right: what the cameras see now. In stream mode, the cameras see the tee only while the strobe is armed, the tee watcher operates and the ball gate is closed. In trigger mode, this part is only a drawing. The list never arms and never triggers; the step page "Focus of the lenses" arms with its button, and only with it. In the list, only the buttons "Connect again", "Switch on", "Switch off", "Connect" and "Disconnect" send a command. "Switch off" of the tee watcher stops the strobe when the present arm uses the tee watcher: the row tells it before you click. |
| Page `Connection` (button "Details..." of step 1) | The controller (port, firmware, protocol version) and each camera (name, serial number, mode), with the last error of the session. For a device with a problem: the cause and "Connect again". To change the port or the cameras, start the app again. "Back to Setup" or Ctrl+2 shows the list again. |
| Page `Camera pictures` (button "Adjust..." of step 2) | The live picture of each camera, with its rotation and its exposure. They are the same values as on the page `Settings`, section "Cameras". The cameras see only a flash. For light, push "Stop the strobe, prepare the light", then push R: the strobe flashes approximately 10 times each second, and no trigger starts a shot. Keep the eyes of persons and animals 100 mm or more away from the emitters: you cannot see the flashes. While the light is on, the page shows each new picture, also a dark one: "The picture is dark: make the exposure time longer." The word "possibly on" tells that the strobe possibly still flashes. When you leave the page or open another window, the app stops the strobe. To hit, leave the page, then push R. |
| Page `Tee zones` (buttons "Set the zones..." and "Change..." of step 5) | The picture of each camera with its tee zone and the ball that the app finds. Refer to "The tee zones" below. |
| Box "Session" (page `Setup`) | The session name, the mode, the arm time, the folder, in capture mode the records with reference data ("reference 12 of 41"), and the counts of critical path stage 3: the ball images in a row (target 100), the first-trigger complete sets of the last 100 attempts (target 95 of 100), the false triggers, the attempts and the missed shots. If the app cannot arm and the hit state does not show all of the reason, the reason. A new session starts with zero counts and an empty window. A continued session starts with its earlier counts and its last 10 records. |
| Header of the record | The page `Play` has this part and the parts below it, but not the messages. At the left: the record number, the reports, the time, the trigger source, the club, the ball type and the player. Below it: the result of the analysis ("Shot data: ok", "partial" with "one camera (a)" for a result from one camera, "failed" or "No shot data"), if the shot went to OpenGolfSim, the calibration and the time of the calculation. The header tells when the window shows an older record. While the data of a new shot come, it tells which record the keys change ("Shot #0043 comes: F, B, L and N change #0043."). During a missed-shot transfer: "Missed shot: receiving data" and the progress. |
| Shot data | Large tiles with the shot data of the record, from the live analysis: ball speed, launch (the vertical launch angle), direction (the horizontal launch angle), club speed, spin (rpm) and spin axis. A speed shows in mph, with the value in m/s in small letters (the files keep m/s). `R` or `L` is the side. Below each number: "measured" or "estimated", and "low confidence" when the confidence is below 0.8. "± 0.4" is the uncertainty (1 sigma). An estimated number is orange and italic. A value with a low confidence has a broken orange border. A value that the analysis did not give shows a dash and "not available", with the reason when the app knows it. The smash factor shows only when the two speeds are measured. The tile "Carry" shows only while the OpenGolfSim output is on; it shows "not available: OpenGolfSim does not name the shot". A record without any value shows the reason in place of the tiles. While a new shot comes, the values, the images, the capture checks and the radar plot of the shot before are dim, and the title is "Previous shot". "analysis..." shows while the analysis of the record runs. The tooltip of a value gives its full text and its method. |
| History | A table with the last 10 records, the newest one first: the values and the result, or the reason why there are no values ("FAIL: no frame B", "NO RESULT: ...", "MISSED"). "~" before a value: it is estimated. "?" after a value: it has a low confidence. A narrow window hides the time, then the club. A row with "-" and "no record: ..." is a trigger that the closed ball gate blocked. It is not a record; a missed-shot record of the same hit takes its place. Click a record to see it again. The app keeps the images and the radar data of the last 3 records only. For an older record, it shows the summary and the shot data. |
| Labels | The current club, ball type and player. A change applies to the next shot. The button "L" applies the current values to the last record; the button and the note field show the number of this record. The note field: type a note for the last record, then push Enter. |
| Reference panel | Only in capture mode, after key D: the values of the second launch monitor for the last record. |
| Images | The image of camera A and camera B. Turn the mouse wheel to zoom. Drag to move the image. Push "Fit images" to see all of each image. |
| Tee | At the left of the capture checks: the state of the tee watcher, for example "NO BALL", "KEEP STILL", "BALL PLACED" or "TEE READY" (a trigger can start a shot), or a problem: "TEE TOO DARK", "WATCH FLASH NOT SEEN" or "NO WATCH FRAMES". Below it: where to move the ball. The drawing shows the tee zone (cyan circle) and the ball that the camera found: green and "still", or yellow and "moves" or "outside". When the ball is outside the zone, an arrow shows the direction to the centre, as in the image of the camera. It is a drawing, not a picture. Without a present result it shows no ball. With "TEE READY", the app does not look at the tee: after 2 s, lines of dashes show the ball of the moment when the gate opened. |
| Capture checks | The record number, PASS (green), FAIL (red) or MISSED (orange), and the result of each check. The checks that the verdict needs are in bold. |
| Radar | Channel Q and channel I, and the detector value. The lines show the trigger, the radar detection, the impact (microphone), the camera trigger and the flashes. |
| Buttons | Ready, Stop, Missed shot, False trigger, Bad capture and Undo. Each label shows its key (section "Keys"). |
| Messages | On each page: the warnings and the errors of the app. Errors are red. The large line shows the newest message in one line; a long message ends with "..." (the tooltip and the list give all of it). |

The menu "Tools" shows the page `Settings` and opens the page `Tee zones`, the unit profile window and the shot browser. It also shows the pages `Focus of the lenses`, `Camera calibration` and `Session calibration`. The menu "Connection" connects the controller or a camera again, shows the section OpenGolfSim and sends the last shot to OpenGolfSim again.

The arm state shows "ARMED" only when the controller reported the arm. It never shows "NOT ARMED" when the strobe can be armed:

| Text | Meaning |
| --- | --- |
| ARMED 287 s | The strobe is armed. The time that remains (from 600 s in minutes). "ARMED (bench test) 5 s": the bench arm. "(link lost)": the app cannot stop the strobe. The strobe disarms at the end of the time. |
| STOP SENT - STILL ARMED | The app sent stop. The controller did not confirm it yet. |
| FAULT - STOP NOT CONFIRMED | A fault. The controller did not confirm the disarm yet. |
| MAYBE ARMED until 14:36:05 (not confirmed), or (stop not confirmed) | The controller did not confirm the arm state. Keep away from the emitters until this time. This text can also stay after the end of a session, and at the start of the next session. |
| MAYBE ARMED (stop not confirmed) | A new session sends stop first: a crashed app can leave the strobe armed. The controller did not confirm the stop yet. |
| FAULT - NOT ARMED | A fault. The strobe is not armed. |
| NOT ARMED, NOT ARMED (stopped) | The strobe is not armed. "(stopped)": the controller confirmed a stop. |
| Arm state not known (no session) | No session is open. |

The window fits a screen of 1366 x 768 pixels. The app opens it maximised. If you show an older record of the history, the keys F, B, L and N still change the last record. The header of the record tells you this.

### Keys

The keys operate when the main window has the focus and no text field is active. The label of each button shows its key first, for example "M  Missed shot". The buttons Ready and Stop are at the right of the top bar. The other buttons are at the bottom.

Esc is different. Esc always stops the strobe:

- In the main window, also when a text field is active.
- In a dialog of the main window. The dialog can also close.
- On the page `Tee zones`, also in a field and while the page asks "Save, Discard or Stay". Your changes stay on the page.
- On the page `Settings`, also in a field and while the page asks "Apply, Discard or Stay". Your changes stay on the page.
- The fault window does not close with Esc.

The Stop button always operates.

On the pages `Setup` and `Settings`, only R, Esc, M, Ctrl+1, Ctrl+2 and Ctrl+3 operate. While a field, a choice, a check box or another control of the page `Settings` has the focus, only Esc operates; a message tells this for R and M. Click beside the field, and the keys operate again. After a selection or a click with the mouse, this is not necessary. The other keys change a record or the values of the next shots, thus they operate only on the page `Play`. A message tells this.

| Key | Function |
| --- | --- |
| Ctrl+1, Ctrl+2, Ctrl+3 | Show the page `Play`, `Setup` or `Settings`. This does not extend the arm time. |
| R | Arm the strobe, or extend the arm time |
| Esc | Stop: disarm the strobe now |
| M | Missed shot |
| F | False trigger (toggle) on the last record |
| B | Bad capture (toggle) on the last record |
| Ctrl+Z | Undo the last label change (in the reference panel: the last change of the reference data) |
| 1 to 9, 0 | Select a club from the first 10 clubs of the club list |
| C, Shift+C | Next club, previous club |
| T | Ball type: the next value of the list normal, radar, marked, radar-marked (after the last, the first) |
| P | Next player |
| L | Apply the current club, ball type and player to the last record |
| N | Type a note for the last record (the note field) |
| Ctrl+T | Manual trigger (`trig`) |
| D | Open the reference panel for the last record, or for the record of a typed text that is not saved (capture mode) |
| Ctrl+D | "No reading" of the second launch monitor for the last record, or for the record in the title of the reference panel (capture mode) |

With firmware 0.7.0 or later (protocol version 5), each key and each button of the main window extends the arm time while the app's normal arm runs. With older firmware, only R and the Ready button extend it. Three actions of the user arm the strobe, and nothing else does:

- R or the Ready button;
- the bench arm on the page `Settings`, after its warning;
- the start of a calibration step, with a button whose text tells that it arms (issue #614). The windows do not have these buttons yet: until then, only a script can send the command. In such an arm, only R and the Ready button extend the arm time, not the other keys.

While a calibration is active (the focus step, the pictures of the board, the state "session calibration"), the app does not arm without the ball gate: set a tee zone and switch the tee watcher on, or end the calibration.

Esc and the Stop button never extend the arm time. The button of the hit state opens a window and does not extend the arm time. Only its button "M  Record it as a missed shot" is the same as the key M, and thus extends it.

Without a session, Esc shows "No session: the app cannot send stop." While the session ends, only Esc and the Stop button operate.

### Settings and tee zones

The page `Settings` (Ctrl+3, or the menu "Tools") has the settings in sections: Session, Tee watcher, Cameras, Trigger, Flashes, OpenGolfSim, Reference device, Unit profile, Firmware and First power. "More settings" shows the values that you do not change usually.

1. Select the section in the list at the left. Each row has the name, the unit, the range and the default of a value.
2. Change the values. A changed row is blue. It tells when the change takes effect, and if it stops the strobe or is not possible now.
3. Push "Apply" at the bottom. It sends the changes of all the sections. "Discard" shows the values in use again.

- If the controller refuses a value, the row shows the reason and the change stays. If the controller gives no answer, the row tells it: push "Read again" to see the value that the controller has. The controller loses its settings at each restart: use a unit profile to keep them.
- If you leave the page with changes that are not applied, it asks "Apply", "Discard" or "Stay". After "Apply", it waits for the answers (5 s after the last one or less). If a change is refused, the app does not go on, and the page shows the reason. R, Ready and Stop never wait for this question.
- The mark beside the tab `Settings` (for example "3 to apply") shows on each page how many changes are not applied.
- A value for a camera that is not connected waits for the camera. To take it back, enter the value from before and push "Apply".
- Without a session you can change the values, but most of them cannot be applied. The row tells the reason.
- Exposure: when the flash settings are known, the core ensures that connected `log2 s` cameras have a manual exposure long enough for the full flash sequence (at least 12 462 us, `exposure >= -6`, for the default 8 flashes). The section "Cameras" shows this minimum and prevents a lower value.
- Rotation: 0 or 180 degrees for each camera. Use 180 degrees for a camera that is mounted upside down (the 0C45:636D cameras of the owner: set 180 degrees for camera A and camera B one time). "Apply" stores the value for this computer (in `capture.ini`, key `cameras/a/rotation` and `cameras/b/rotation`). During a session it applies at once, but not while the strobe is armed: push Stop, wait 2 seconds, then push "Apply". The field is locked until the answer comes (5 seconds or less). Without a session it applies at the start of the next session. The page `Camera pictures` has the same setting beside the picture. The camera layer turns each frame, thus the pictures, the records and the tee watcher get the turned frames. After a change of the rotation, set the tee zones again and do the camera calibration again: the app does not use those of the other rotation. The row tells this before you push "Apply". The default is 0 degrees; the app does not set 180 degrees by the camera model, because the mounting is a property of the enclosure, not of the camera.
- Flashes, "More settings", with firmware 0.14.0 or later: "Club: how the flashes find the impact" has the choice "Radar curve (2)". The controller then follows the club on the radar and predicts the impact. "Club: distance from the radar to the impact" is approximately 50 mm at the normal place of the unit. "Club: learn the distance from the shots" moves this distance step by step to the value of your setup, from 3 good shots or more. It shows the learned distance, the number of the shots, and a new value that waits: with firmware 0.15.0 the app sends it between two shots, and the next shot uses it. With firmware 0.14.0 it sends it only while the strobe is not armed, thus it is used from the next arm. If you set the distance, or after a new session calibration, the learning starts again. If the sound is more than 7 ms from the predicted impact in 5 shots one after the other, the page tells it: the distance is possibly far from the value. Measure it and set it by hand. `flopshot-record` does not learn the distance. While the learning is on, a different distance in the unit profile alone does not open the profile window. To keep the learned distance, save the present values in the unit profile. With older firmware, the row tells that the function is not available.
- Tee watcher: on or off, the watch flashes, and the time that the ball must be still (0.5 s to 3 s, default 1 s). The tee watcher finds the ball in the tee zone, and the controller starts a shot only when the ball is there. It needs firmware 0.5.0 or later. First set the tee zones on the page `Tee zones`. "Off" stops the strobe when the present arm uses the tee watcher.
- First power: the bench arm, only for the first-power procedure of the timing and strobe board. Read [the safety document](../../docs/safety.md) before you use it. A click on its button opens a warning. Only a click on "Yes" arms the strobe. The default answer is "No". No key starts the bench arm, also not with Tab: use the mouse for "Yes".

The menu "Tools" also has the unit profile:

- Unit profile: the controller settings and the camera controls of this unit, stored under a name (issue #427). The controller loses its settings at each restart. Adjust the values in a session, then push "Save the present values as...". At the next session start the app shows the differences between the active profile and the present values. It sends nothing until you push "Apply the differences..." and click "Yes", and it sends only while the strobe is not armed. "Compare with the firmware defaults" shows the differences from the defaults of the firmware; apply them to set the controller back. A profile contains only values, and it never arms the strobe. The details are in the [capture app design](../docs/capture-app-design.md), section 10.2.

**The focus of the lenses** (optional). On the page `Setup`, push "Focus..." or use the menu "Tools", "Focus of the lenses...". Give the board and its measured sizes one time on the page `Camera calibration`: the app keeps them, and the page shows them. Read the warning, then push "Start the focus step: this arms the strobe". You do not push R, and a tee zone is not necessary. Go to the unit only when the page tells "on". Turn the lens until the value is at its mark, and lock the lens. "The focus is set" ends the step and stops the strobe. The strobe also stops when you leave the page, when another window opens or comes to the front, and when you push Stop. An arm of the tee watcher that was on before the click goes on after the step: push Stop. If the page tells "possibly on" after the end, keep away from the emitters and push "End the focus step" again, or push Stop. The keys do not make this arm time longer: only R and Ready do.

**The camera calibration.** On the page `Setup`, push "Calibrate..." of the step "Camera calibration", or use the menu "Tools", "Camera calibration...". Select the file of your board, and give its measured sizes. Select with "Take each picture" if the app takes a picture when the board is in the box and still, or by the time. Read the warning, then push "Start the pictures: this arms the strobe". You do not push R, and a tee zone is not necessary. The pictures start by themselves when the light is on: go to the unit when the display shows GO TO THE UNIT. The display tells in large letters when to hold the board still and when to move it, if the last pose is good or why not, the count, and what is missing. The live pictures show the board, the box for the next picture and the areas that are done. They are as a mirror. By the time, the buttons "-" and "+" change the time of a pose. "Calculate now" calculates with the pictures until now. After a pause or a refused result, "Continue with these pictures: this arms the strobe" adds pictures. "End" ends the step and stops the strobe that the step armed. The strobe also stops when you leave the page, when another window opens or comes to the front, and when you push Stop. An arm of the tee watcher that was on before the click goes on: push Stop. The page also makes a kept calibration active, and it calculates again from a folder of pictures.

**The tee zones.** On the page `Setup`, push "Set the zones..." of the step "Tee zones", or use the menu "Tools", "Tee zones...". To show the page changes nothing: the strobe stays as it is.

1. Put a ball on the tee. The app then also keeps the size of the ball image.
2. Get a picture. The cameras see only a flash. Push "Stop the strobe, prepare the light", then push R: the strobe flashes approximately 10 times each second, and no trigger starts a shot. Keep the eyes of persons and animals 100 mm or more away from the emitters: you cannot see the flashes. If you have a continuous 850 nm lamp, push "Stop the strobe, use a lamp" in place of it (this button shows only in trigger mode). It also operates while the controller is not connected, but the app then cannot stop the strobe: the page tells it.
3. In each picture, click the centre of the tee and drag to set the radius, or type the numbers below the picture. A dashed circle is not saved.
4. Read the line at the bottom: it tells what Save does to the tee watcher and to the strobe. If the strobe is armed for a hit and the ball is in the new zone, the ball gate can open after Save: a hit starts a shot. Then push "Save tee zones". The circle is solid when the app saved the zone. If the zone is not saved, the reason shows there, and your changes stay.
5. Leave the page. The light ends. Push R to hit.

- **Zones of the last session.** The page tells "Kept from the last session: check the circle in the pictures." Get a picture. If the two circles are at the tee, push "The zones are correct". Else, set them again and save.
- If you leave the page with zones that are not saved, it asks "Save", "Discard" or "Stay". The light ends at once, also if you select "Stay": the page tells "The light ended. R now arms for a shot." R, Ready and Stop never wait for this question.
- **The size of the ball.** Save measures the ball on the tee. If no ball is on the tee and you did not change the zone of a camera, the app keeps the size that it has. If you changed the zone, the page tells that the app has no ball size: put a ball on the tee and save again.
- If the page tells "Not saved", push "Save tee zones" again. "Discard" shows the zones that the app reported last.
- The page also has a centre cross and a focus value. Turn the lens until the focus value is at its maximum. The "best" value is the best median of 5 frames. Lock the lens.

### Capture mode and the reference data

A session has one of two modes. Select it in the start-session window, or in the menu "Session", "Mode":

- **Capture mode** (selected at the first start of the app; after that, the window selects the mode of the last session): you can type the shot data of a second launch monitor (Rapsodo MLM2PRO) after each shot. This is the reference data (`reference.json` in the record folder). The OpenGolfSim output is off.
- **OpenGolfSim mode**: the OpenGolfSim output can send the shots. There is no reference panel.

To type the reference data in capture mode:

1. After a shot, push D. The reference panel opens for the last record, and its first field has the focus. The title gives the record number.
2. Type each value as the screen of the device shows it: "125.3", "-3.2" or "3.2 L". Tab goes to the next field. Leave a field empty if the device gives no value.
3. Push Enter. The app saves the values, and the keys of the main window operate again. An orange border tells that a value is not usual for a golf shot: the value is saved, examine it.
4. If the device did not read the shot, push Ctrl+D.
5. To undo the last change, push Ctrl+Z in a field of the panel, or push "Undo reference". Again: redo. This operates only while the title shows the record of the last change. For an older record, use the shot browser.

Esc always stops the strobe, also in a field of the panel. It saves nothing.

The settings are in the start-session window (push "More...") and on the page `Settings`, section "Reference device" (menu "Session", "Reference data settings..."): the ball type for the device, the serial number and the versions of the device, its position, the units that you type, the sequence of the fields (the field keys, separated by commas; empty: all the fields), and "Open the panel automatically" (after each record). Set the sequence of the fields to the sequence of the screen of your device. Take away the fields that you do not type.

To change the reference data later, select the record in the shot browser and open the side tab "Reference".

### Shot browser

The shot browser shows the recorded sessions and records. Use it to examine the records, to change the labels, to see the statistics and to export a data set. Select "Shot browser" in the menu "Tools". The browser opens also without a session and while a session records.

1. Select one or more sessions in the list at the left. To find a session, type a part of its name.
2. Set the filters: verdict (pass, fail, missed), club, ball, player, false trigger, bad capture, failed check, date range, a text of the note, and the reference data ("Reference", "No reading", "Ref. source"). "Clear filters" removes all the filters. The count shows the number of records that the filters let through.
3. Click a record in the table. The tab "Record" shows its shot data, its images, its checks and its radar data. Turn the mouse wheel on an image to zoom. Click a column title to sort the table.
4. To change the labels of one record, select the record. Select a club, a ball type or a player in the list, or type a value and push Enter. Type the note and push Enter (or "Save note"). Click "False trigger" or "Bad capture". Each change goes into the history of `labels.json`. "Undo" sets the last change back.
5. To change more than one record, select the records (Ctrl+click or Shift+click). Select the club, the ball type or the player: the browser asks, then changes all the selected records. "Mark bad" and "Mark good" set or clear the bad-capture report of the selected records. The browser does not delete a record.
6. To find the records without a club, a ball type or a player, select "(none)" in that filter.
7. To change the reference data of one record, open the side tab "Reference" of the tab "Record". "Save" writes all the values. "No reading", "Clear" and "Undo" change the record too. The table below the buttons compares each value with the FlopShot value: the last column is FlopShot minus reference. A grey difference has a value that is not measured. The column "Reference" of the records table tells which records have reference data.

The shot data of the tab "Record" is the best analysis result of the record:

- The first line gives the result: "Shot data: ok", "Shot data: partial" or "Shot data: failed" with the reason. "one camera (a)" tells that only camera A gave the result. At the right are the result file, the run, the origin (`live` or `replay`) and the version of the analysis.
- Each of the six values (ball speed, vertical launch angle, horizontal launch angle, club speed, spin rate, spin axis) shows with its status: "measured" or "estimated". "low confidence" tells that the confidence of the value is less than 0.8. A speed shows in miles per hour first, then in m/s. `-` tells that the analysis gave no value. Hold the pointer on a value to see the method and the confidence.
- The line "Flags" gives the names of the quality flags of the result. Hold the pointer on the line to see the text of each flag.
- "No shot data" tells that the record has no analysis result: the analysis did not examine the record, or the record is a missed-shot record. If a result file is damaged, the line gives the file.
- While a session records, the shot data of a new shot shows a short time after the capture. "Read again" reads the selected sessions again: use it after `flopshot-analyse` added results to a session.

The tab "Statistics" shows the statistics of the selected sessions. The rows "Shot data: ..." count the shot records by the result of the analysis (ok, partial, failed, no result) and the results from one camera. Each of the six values has two rows: the mean and the standard deviation (the sample standard deviation, divisor n - 1) of the measured values, and the number of measured and of estimated values (the row with ": values" in its title). These rows, the CSV file and the report use m/s, degrees and RPM. "Save CSV..." writes a CSV file with one row for each session. "Save report..." writes an HTML page with charts. The default folder is `reports` in the data root.

The tab "Labels" is the labelling view (task V9-T2): mark the ball images and the club head images in the frames of the selected record (`annotations.json`), with the finder labels and the VLM labels. The tab "Review queue" (task V9-T4) lists the frames that a person must look at. The capture app design, sections 10.2 and 11.1, gives the functions and the keys.

"Export the shown records..." exports the records that the filters show. Select "Manifest only" (the manifest gives the paths of the original files) or "Manifest and a copy of the files". Give a new folder (the default is a new folder in `exports` in the data root). Push "Export". Wait until the window shows the result. Each line of the manifest has the shot data of its record (the object `analysis`), and the result line gives the number of records with shot data. A record with reference data also has the object `reference`, and the export then contains the table `reference.csv`.

- A change of a record of the session that the app records goes to the capture core. The core writes it in sequence with the label keys of the main window. If the core refuses the change (for example, the labels changed at the same time), the message line of the browser shows it in red. Do the change again.
- If the session ended before the browser sent a change, the browser shows "The session ended. Do the change again.".
- The browser does not close while an export runs or while a change of the labels or of the reference data is not complete. Wait, then close it again. The app does not close then either.
- The questions and the file windows of the browser do not block the Stop button of the main window.
- A session that a different FlopShot app has open is locked. The browser shows an error and does not change its records. Close the other app, then try again.
- The browser does its file work in its own threads. Thus the capture does not wait for the browser. It reads the session that the app records again after each record.
- The keys of the main window do not operate in the browser. Esc in the browser sends stop to the controller, as in the other windows of the app. The browser stays open.

### Fault

If the firmware reports a fault of the strobe, a red window opens over the main window. It shows the text of the firmware. If the text tells you to disconnect the power supply, the window shows this instruction first, and the title says that the emitters can still be on. Do it immediately. The app does not arm the strobe until you close the window. Esc, Space and Enter do not close this window: click its button. Do the steps of the fault text before you arm again. If the text tells you to restart the controller, restart it first.

"Watch flash not seen" and "No watch frames" are not faults of the strobe. The tee watcher does not see the watch flashes, or a camera gives no images. The app stops the strobe and shows an error message, but no window opens. Examine the cameras, the zones and the strobe, then push R to arm again.

### Continue a session after a crash

If the app stopped before the end of a session, the start-session window shows the session in "Sessions with no end". There is no such offer when the app runs with `--sim` or `--play`.

1. Select the session. The text below the list tells if its last session calibration can be used.
2. Push "Continue the session". The session continues in the same folder, with the next record number, and with the club, the ball type and the player of its last record.
3. If the unit moved, or if the text tells it, do the session calibration again.
4. Push R to arm the strobe.

The session continues in its own mode and with its own settings of the reference data. The mode and the settings in the start-session window apply only to a new session. The option `--opengolfsim` does not change the mode. If the session is in capture mode, the OpenGolfSim output stays off. To use the output, select OpenGolfSim mode in the menu "Session", "Mode", then push Connect. The reference data that you saved before the crash stays. A typed text that you did not save is lost.

"End the session" asks a question first, then writes the end of the session with the time of its last event or of its last record (the later one). The records stay. If you do nothing, the session stays in the list. When the offer is shown, the start-session window completes the records that only waited for their rename, and the shot browser shows them.

### End the session

Select "End the session" in the menu "Session" or in the menu of the button `Session`, or close the main window. The app sends `stop` to the controller, writes the open records and ends the session. If you close the main window, wait until it closes.

After the end of a session, the page `Play` shows the number of shots and two buttons:

- "New session with the same values" asks one question. Then it starts a session with the name, the player, the club, the ball type, the mode and the other values of the last new start, but without the text of the notes. The option `--opengolfsim` comes before the kept mode. Before your first new start, this entry is disabled: a session that you only continued gives no values.
- "Start a session..." opens the window "Start a session".

A new session does not arm the strobe. Push R.

### The console window (Windows)

The app writes its log lines in the console window (the terminal) where you started it, and in the log file (section "The log file"). The command `flopshot-app` has no console window (section "Start with no terminal").

- Do not close the console window while a session is open. This stops the app immediately: the app cannot send `stop`, and the strobe stays armed until the end of its arm time (a maximum of 600 s). Close the main window of the app first.
- Ctrl+C in the console window has the same effect as a close of the main window, without the question: the app sends `stop`, ends the session and closes. Wait until the window closes. If the app still writes the zip file of a problem report at that time, the session ends too, but the window stays open and shows a message. Close it again after the save (or push Ctrl+C again). While the connection page is open, Ctrl+C closes the page, as the button Close does: the app stops and no session starts.
- Do not select text in the console window while the app operates. In a Windows console with QuickEdit mode, a selection stops the log output of the app until you push Enter or Esc. This can also delay the work of the app (for example `stop`). To disable QuickEdit mode, click the icon of the window, select Properties, and clear "QuickEdit Mode".

### The log file

`flopshot` and `flopshot-app` write a log file for each run in the folder `%USERPROFILE%\FlopShot\logs`, for example `flopshot-20261224T101500Z-p1234.log` (the start time in UTC and the process id). `--log-dir` gives another folder.

- The first lines have the version of the app, Python, the operating system, the options and the settings. An error that the app did not expect is in the file with its traceback (the level CRITICAL).
- At 5 MB the file gets the suffix `.1` and a new file starts (at most 3 old parts). If another program has the file open, the file can become larger. The app keeps the files of the newest 20 runs.
- If the app cannot write the file (for example the disk is full), the console window gets one warning. The app continues, and it tries again after 30 s (for an unexpected error at once).
- If the process crashed, the stack is in the file with the end `.fault.log`.
- The file can have the paths of your user folder, the names of the players and the place of the session. Look at it before you give it to another person. It has no API keys from the settings.

The design document, section 12.1, has the details. The other commands (for example `flopshot-record`) write no log file.

### Make a problem report

If the app has a fault, make a problem report and attach it to the GitHub issue. The report is one zip file. The app never uploads it.

1. Select "Save a problem report..." in the menu "Help". A session can be open.
2. Select the session and the records. The default is the session that runs (else the newest session) and its last 5 records.
3. Clear the check box of the images if a person is in them and you do not want to give them to other people. The app does not change the images.
4. Click the files in the list and read their text. The app replaced the user name, the user folder, the computer name and the player names. Your notes stay in the report. [The capture app design](../docs/capture-app-design.md), section 12.2, tells all the entries and the limits of the replacement.
5. Push "Save..." and select a folder that is not a session folder.

Each person who can read the GitHub issue can download the file that you attach to it.

The item "Open the log folder" of the same menu opens the folder of the log files.

### Options

With `--sim`, `--port` or `--tcp`, the app does not show the connection page and does not change the stored connection. `--camera-a`, `--camera-b`, `--camera-mode` and `--no-cameras` have priority over the selection of the page, for this run only: the page shows them as fixed fields, and the app does not store them. The live images of the page use `--camera-stream-focus`. If the options and the selection give the same camera for A and B, the app does not start a session: the page (or the console) shows the reason.

| Option | Function |
| --- | --- |
| `--sim` | The simulated controller and two test cameras |
| `--port COM5` | The serial port of the controller |
| `--tcp 127.0.0.1:7878` | A simulated controller (`flopshot-sim`) in a different terminal. The port must be 1 to 65535. |
| `--every 15` | With `--sim`: the time in seconds between two shots while the simulated controller is armed |
| `--seed 1` | With `--sim`: the random seed of the simulated controller |
| `--play FOLDER` | Only with `--sim`: the simulated controller plays the records of this synthetic session (section "Play a synthetic session") |
| `--speed 1` | With `--play`: divide the time between two shots of the session by this value |
| `--data-root FOLDER` | The data root (default `%USERPROFILE%\FlopShot\data`) |
| `--camera-a TEXT`, `--camera-b TEXT` | The USB serial number or a device path of each camera |
| `--no-cameras` | Do not open the cameras |
| `--camera-mode stream` or `trigger` | The mode of the real cameras. Default: `stream`. `trigger`: the controller triggers the cameras (they need the hardware trigger). The tee watcher with its watch flashes operates in the two modes. The session calibration operates only in `stream`. In `stream`, the app sets `camera_sync` to `delay` for the session and sets the earlier value again at the end. This needs firmware 0.5.0 or later: with older firmware the app does not arm the strobe. In stream mode, a shot record has all the frames from 50 ms before the radar detection to 150 ms after it: approximately 25 frames for each camera, 3 MB to 16 MB for each shot ([shot record format](../docs/shot-record-format.md), section 5.7). |
| `--camera-backend auto`, `mf` or `dshow` | How the app reads the cameras in stream mode. `auto`: the Media Foundation reader of the app, or DirectShow if its compiled library is not there (a message tells it). `mf`: only the reader; without the library the session does not start. `dshow`: only DirectShow. The trigger mode always uses DirectShow. Default: the value `cameras/backend` that is stored on this computer, else `auto`. There is no field for it on the page `Settings`. |
| `--camera-stream-focus auto` or `manual` | The flag of "Focus" that gives the stream mode, only for a camera of a model that the app does not know (section "Camera models"). For a camera of a known model (32E4:9281, 0C45:636D) the table applies: the same value is accepted, another value is refused and the camera does not open. |
| `--opengolfsim` | Each new session starts in OpenGolfSim mode (you can change it in the start-session window), and the OpenGolfSim output is on from the start: it connects when the session starts (section "OpenGolfSim in the app"). Without this option the output is off until you push Connect. |
| `--opengolfsim-host HOST`, `--opengolfsim-port PORT` | With `--opengolfsim`: the OpenGolfSim host and TCP port for this run (the app does not store them). Default: the values of the page `Settings`, section "OpenGolfSim" (first `127.0.0.1` and `3111`). A bad value gives an argument error. A host that is not this computer gives a warning in the main window. |
| `--no-live-analysis` | No analysis of the shots during the session (section "Live analysis"). Without this option each shot record gets its `analysis.json`. |
| `--log-level info` | The level of the log file and of the console lines: `debug`, `info` (default), `warning` or `error` |
| `--log-dir FOLDER` | The folder of the log files (default `%USERPROFILE%\FlopShot\logs`) |
| `--env` | Show the versions and the clock resolution, then stop |
| `--version` | Show the version of the app, then stop |

The app shows a warning for an option that it does not use: `--no-cameras`, `--camera-a`, `--camera-b`, `--camera-mode trigger`, `--camera-backend` and `--camera-stream-focus` with `--sim` (the test cameras), `--every` and `--seed` without `--sim`, `--speed` without `--play`, and `--opengolfsim-host` and `--opengolfsim-port` without `--opengolfsim`. Without a controller option, the warning tells which options the app uses only with the simulated controller, or only without it. The app refuses `--play` without `--sim`.

The app keeps the connection (the controller, the cameras and the camera mode of the connection page), the club list, the players, the unit profiles, the last values of the start-session window (also the settings of the reference data and the mode, but not the text of the notes) and the OpenGolfSim settings (host, port and the switches that you set in the tab; never "on", for safety: the app connects only after Connect or `--opengolfsim`) for the next start (on Windows, in the file `%APPDATA%\FlopShot\capture.ini`).

### OpenGolfSim in the app

Menu "Connection", "OpenGolfSim..." (or the section "OpenGolfSim" of the page `Settings`) connects the app to OpenGolfSim (issue #61):

- Type the host and the port (default `127.0.0.1` and `3111`), then push Connect. A bad value shows an error and sends nothing. A host that is not this computer gives a warning: the shot data goes to another computer. While the output is on, the host and the port are locked. Push Disconnect to stop the output.
- The output starts off at each start of the app (except with `--opengolfsim`). It belongs to the session: without a session the tab says that the app connects when a session starts. It stays on for the next session of the same run, if that session is in OpenGolfSim mode.
- The output operates only in OpenGolfSim mode (section "Capture mode and the reference data"). In capture mode Connect does nothing, and the tab tells why. A session in capture mode, or a change to capture mode, turns the output off: push Connect again after a change to OpenGolfSim mode. "Send the last shot again" is also not possible in capture mode. The tooltip of the badge tells the mode. With `--opengolfsim`, the output is on again for the next new session in OpenGolfSim mode, until you push Disconnect.
- "Send estimated values" (on by default: most shots are estimated today) and "When a shot has no spin" ("Do not send", "Send a default spin" with its rpm, "Send 0 rpm") apply at once, also while connected. Select a club in the main window: the club gives the spin of a shot. A shot without a measured direction goes with HLA 0 and the note "direction not measured: sent as 0".
- The status area shows the connection (OFF, CONNECTING, CONNECTED, DISCONNECTED with the reason; the app tries again), the last sent shot with the values and notes that went (`last_sent_shot` of the status; a later change of a switch does not change them), the result of OpenGolfSim, the last shot that was not sent with its reason, and the last error (it goes when the connection is back). A new session clears it. The window opens no socket and reads no record file.
- **The badge** in the top bar shows the link: `OGS OFF` (grey: the output is off), `OGS ...` (grey: it connects), `OGS OK` (green: connected), `OGS ERR` (orange: no connection; the app tries again). The tooltip gives the address, the status that OpenGolfSim shows ("ready" or "busy", with the reason) and the last error.
- **The result of each shot** is in the header of the record: "OpenGolfSim: sent", "sent (no acknowledgement)", or "not sent" with the reason. The tooltip gives all of the text. In the history, "no OGS" and orange letters mark a shot that did not go, and "sent to OpenGolfSim" marks a shot that went. A shot that was made while the output was off shows nothing.
- **"Send the last shot again"** (the button in the tab, and the menu "Connection") sends the last shot record of the session, also a shot that was made while the output was off. The app asks first when OpenGolfSim has the shot or possibly has it: a second send gives the shot two times. The tooltip tells why the action is not possible, for example for a false trigger. The app never sends a shot again by itself.
- "Send test shot" first says "Test shot queued", then "Test shot sent" with the answer of OpenGolfSim, or "Test shot not sent" with the reason.
- **Live shots**: the output sends the result of the live analysis of each shot, when its `analysis.json` is on the disk (section "Live analysis"). "Send test shot" sends 150 mph, VLA 12.5 degrees, HLA 0, 2500 rpm, spin axis 0 (only while connected); `flopshot-opengolfsim-send` sends a recorded session. **The test shot is a real shot for OpenGolfSim**: it goes into the OpenGolfSim session. Use the practice range.

## Live analysis (issue #90)

`flopshot` and `flopshot-record` analyse each shot record after it is written, in two worker processes of their own: the capture does not wait. The result is the file `analysis.json` of the record, with `origin` `"live"` (shot record format, section 12). One line in the log gives the result, for example `record 3 analysis (analysis.json): partial: ball 56.0 m/s (estimated), VLA 11.8 deg (estimated), HLA 2.1 deg (estimated)`. The OpenGolfSim output sends a shot only after its file is on the disk. The main window of `flopshot` shows the result in its shot data panel (section "Main window").

- Calibration: a real session uses the stored camera calibration and the newest session calibration made before the shot, as `flopshot-analyse --calibration real`. A session calibration that you make during the session is used from the next shot. When you select a new camera calibration after a session calibration, the app solves the session calibration again with it, from the fixture frames in memory, and the next shots use the result. If the app cannot do this (for example after a restart of the app, or when the unit moved), the main window shows a warning: do the session calibration again. Without a session calibration, a new camera calibration is used from the next shot. A played synthetic session uses the synthetic calibration.
- Without a camera calibration that can be used (none, another rotation or image size, a file that is missing or damaged), the live analysis gives no ball speed and no launch angle for that shot (since analysis 0.19.0, issue #627). There is no club speed from the images either. The radar can give a club speed with the status "estimated", if the microphone heard the impact. No shot goes to OpenGolfSim, and no setting changes this: calibrate the cameras. With a camera calibration but no session calibration that applies (none made yet, or the newest one failed), the result has no horizontal launch angle, and OpenGolfSim gets 0. A missing session calibration does not block the send, but the rules of the output apply: with the switch "Send estimated values" off, a shot with an estimated ball speed or launch angle is not sent. The main window shows a warning that stays while the OpenGolfSim output is on. The warning gives the reason, and its tooltip gives the rules of the output. Do the steps "Camera calibration" and "Session calibration" of the page `Setup`.
- In trigger mode (one picture with all the flashes), most shots have no launch time since analysis 0.19.0 (issue #627): the same images agree with launch times that are one flash period apart. Such a shot has no impact time, no club speed from the images and no difference to the microphone. The radar can give a club speed with the status "estimated", if the microphone heard the impact. The ball speed and the launch angles do not change. The stream mode is not affected.
- `flopshot-analyse --calibration real` does not use the nominal calibration in place of a camera calibration of another rotation or image size, or of a damaged file: that record fails with the message.
- In a session with a session calibration, the analysis of each shot waits for the movement check of that shot, with a time limit of 2 s. Thus the first shot after a movement of the unit has the flag `unit_moved`. The usual time of one check was 0.25 s to 0.55 s (two images of 1280 x 800, a cloud computer with 4 processors while other processes ran, not the capture computer). A shot that reaches the limit does not meet the time target of less than 2 s.
- Each shot gets its analysis, in sequence. When 5 shots wait, the log gives a warning. When 50 shots wait, the next shot gets no live result (the warning names it): use `flopshot-analyse` on the session later.
- At the session end the app waits at most 10 s for the shots that wait; the last shots also go to OpenGolfSim. A warning names the shots that the wait did not cover.
- The two worker processes (two more Python processes in the task manager) start with the session and end with it. If they do not start or stop, the app calculates the shot itself, and one message tells it: no result is lost. To keep the calculation in the process of the app for the search of a fault, set the environment variable `FLOPSHOT_LIVE_WORKERS` to `0` before the start.
- `--no-live-analysis` switches it off. The main window then shows "No shot data".

## Time test of the live analysis (issue #93)

The time test measures the time from the impact of a shot to the moment when the app has the shot data (task V5-T4). The first target is less than 2 seconds. The result that counts is the result on the capture computer, while OpenGolfSim operates on it.

The tool plays synthetic sessions as live shots, as `flopshot-record --sim --play` does (section "Play a synthetic session"): the simulated controller, the session player, the test cameras, the real core, the real storage writer and the real live analysis. It opens no serial port and no real camera, and it never arms a strobe. **It sends nothing to OpenGolfSim**: OpenGolfSim is only a load on the computer.

### Steps on the capture computer (Windows PowerShell)

1. Open PowerShell in the folder `software\host`. Get the code and the packages:

       git switch main
       git pull
       uv sync --locked

2. Prepare the computer:
   - Close the capture app.
   - Start OpenGolfSim and open its practice range.
   - Close each other program that uses much processor time.
   - Make sure that the computer does not go to sleep during the run.
   - The disk of the user folder must have more than 2 GB free. The played sessions are written into the output folder. With less than 2 GB free the app does not arm the strobe, and no shot has shot data. The tool examines this before the run and stops with a message.
3. Do the run with this one command:

       uv run python -m flopshot.runner.livetime --note "OpenGolfSim runs on the practice range"

   The first run renders 72 shots of the full image size (some minutes). Then it plays 72 shots with 15 s between two shots (18 minutes). A later run does not render again.
4. Optional: do a second run without OpenGolfSim, for a comparison. Close OpenGolfSim, then:

       uv run python -m flopshot.runner.livetime --note "OpenGolfSim does not run"

5. The last lines on the console give the folder of the report: `FlopShot\live-time\<date and time>` in the user folder. Paste the text of `live-time.md` into issue #93. Attach `live-time.csv` if the single shots are of interest. Do not attach the played sessions (the subfolder `played`): their `session.json` has the name of the computer.

**Do not use `--opengolfsim-send` for this test.** With that option OpenGolfSim plays each synthetic shot as a real shot (table below). Without it the tool sends nothing to OpenGolfSim.

Ctrl+C stops the run. The report then has the shots that were measured before, and a line that tells that the run was stopped. If Ctrl+C stops the render, the next run can tell that a session is not in the index of the sets: remove the session folder that the message names, then start again.

### What the tool does

1. The tool makes the sessions: 12 shots of each of the sets `full-driver`, `full-irons` and `full-wedges` at 0.5 m and at 0.7 m, with the full image size (1280 x 800). It keeps them in the folder of `--sets`. A later run does not make them again.
2. It plays each session. The time between two shots is that of the session (15 s). `--every 8` gives a shot each 8 seconds.
3. It writes the report: `live-time.md`, `live-time.json` and `live-time.csv` (one row for each shot), in the folder of `--output`. The played sessions are in the subfolder `played`. The texts of the report do not have the folders of the computer: the output folder, the folder of the sets, the home folder and the temporary folder show as `<output>`, `<sets>`, `<home>` and `<temp>`.

The exit code is 0 for a complete run where each shot that counts has shot data. It is 1 if the run was stopped, if the app gave an error at the end of a session, or if a shot that counts has no shot data. A time above the target does not change the exit code: the report tells it.

| Option | Meaning |
| --- | --- |
| `--set NAME[:COUNT]` | A set of `flopshot-synth sets`, with its number of shots. Give the option again, or names with commas, for more sets. Default: `full-driver`, `full-irons`, `full-wedges`. Example: `--set full-wedges:40`. |
| `--count N` | The shots of each set and distance without its own count. Default: 12. The first 12 shots of `full-wedges` have 3 slow wedge shots; the first 24 have 5. |
| `--distance` | The distances in metres, with commas. Default: `0.5,0.7`. |
| `--profile` | The profile of the sets. Default: `study` (8 flashes). |
| `--size` | `full` (the default): 1280 x 800 pixels, the real load. `ci`: 320 x 200, only to try the tool. |
| `--sets FOLDER` | The folder of the rendered sets. Default: `FlopShot\live-time\sets` in the user folder. The sets of a count N are in `<FOLDER>\full-N`, in the layout of `flopshot-synth sets <folder> --count N`. Do not put this folder into the repository. |
| `--sessions FOLDER` | Play these synthetic sessions (a session folder, or a folder with session folders) and render nothing. Then `--set`, `--count`, `--distance`, `--profile` and `--size` do not apply. |
| `--workers N` | The processes that render the images. Default: 2. |
| `--every S`, `--speed F` | A shot each S seconds, or the time of the session divided by F. Default: the time of the session (15 s). |
| `--output FOLDER` | The folder of the report and of the played sessions. Default: `FlopShot\live-time\<date and time>` in the user folder. Its disk must have more than 2 GB free. |
| `--note TEXT` | A text for the report: the other programs that ran, for example `"OpenGolfSim runs on the practice range"`. |
| `--slow-speed V` | Another speed limit of the group "slow wedge shots", in m/s. Default: 1.05 times the ball diameter divided by the flash interval of the record. |
| `--target S` | The time target in seconds. Default: 2. |
| `--opengolfsim-send HOST:PORT` | ALSO switch on the OpenGolfSim output of the app during the measure. **OpenGolfSim then plays each synthetic shot as a real shot**: use the practice range. The host and the port are mandatory (OpenGolfSim on the same computer: `127.0.0.1:3111`). The output sends the default spin for a shot without a spin value. Without this option the tool sends nothing. |

**How the time is measured.** One clock: `time.perf_counter_ns()` of the computer. The impact is the impact of the played shot: `times.impact_us` of `truth.json` of the source record (for a set without the club head: `times.launch_us`, the time when the ball starts), moved into the clock of the simulated controller by the offset of the player. The stages of one shot:

| Stage | From ... to | What is in it |
| --- | --- | --- |
| 1 `capture` | The impact to the event `RecordCompleted` | The radar window of the controller (`radar_post_ms` of the record), the lines of the shot (30 ms after the window in the simulator), the frames, the checks |
| 2 `record` | To the event `RecordWritten` | The storage writer writes the record |
| 3 `queue` | To the start of the analysis job | The wait for the analysis of the shot before. It is 0 when the time between two shots is sufficient. |
| 4 `read` | To the start of the calculation | The analysis thread reads the record from the disk (the tool loads the analysis code before the first shot) |
| 5 `analysis` | The calculation | `times.duration_ms` of `analysis.json` |
| 6 `result` | To the end of the write of `analysis.json` | The storage writer writes the result file |
| 7 `event` | To the event `AnalysisWritten` at a listener of the app | The core handles the result of the writer. This is the moment "the shot data is available". |

The total is the sum of the stages. Not in the total:

- **The time that the real controller adds to stage 1.** Stage 1 is the simulated controller: approximately 0.14 s (the radar window after the trigger of the simulator and its send delay). With the real firmware, the time from the impact to the `shot_end` record is estimated at 0.2 s to 0.5 s (capture app design, section 7.1). Thus the total with the board is probably up to approximately 0.36 s longer than the total of the report. The report computes this difference from the median of stage 1 of its run. Task V12-T6 measures the time with the board.
- The time from a real camera to the computer. The test cameras give the frame 30 ms and 34 ms after the camera trigger. Task V12-T6 measures the full time with the board.
- The time of the lines on a real serial link (the simulator sends them at once).
- The user interface in the process of the app. In the real app the user interface is in the same process as the analysis thread, and it draws the images of each record. The tool has no user interface.
- The tee watcher. The played records have no watch frames.
- The real calibration. A played synthetic session uses the synthetic calibration with two cameras. A real session reads its stored calibration files for each shot. Thus a real shot can take a different time.
- The wait for the movement check. In a real session with a session calibration, the analysis of each shot waits for the movement check of the shot (usually 0.25 s to 0.55 s on a cloud computer, at most 2 s; section "Live analysis"). The played sessions have no movement check, thus the tool does not measure this wait.
- The screen. The user interface reads its events each 30 ms (`DRAIN_INTERVAL_MS` of `ui/bridge.py`), then it draws.
- The load of the analysis code. The app and its worker processes load it at the start of a session. Only a shot that comes before the workers are ready waits for them; that wait is in stage 5 of the first shot. The report gives the time that a new Python process needs to load the code.

**A marked ball (issue #306).** A set of a marked ball (the spin sets `spin-placed` and `spin-nominal` of `flopshot-synth sets`, profile `measured`) is played as a marked session. The tool knows it from the ball label of the first source record (`marked` or `radar-marked`). The app starts the session with that ball label and the club of the first record; before each next shot the tool sets the club of the next source record (`SetCurrent`, as a person does). Thus the live analysis runs the spin step with the spin model of the club, as for a real marked shot. The app makes the warm-up of the spin step itself (its own thread, when the ball label becomes marked; capture app design section 16.1): the tool does not do it. The mark fields stay in the memory of the worker processes of one session, thus each marked session has a warm-up. The report gives the warm-up time of each session (column "Spin warm-up") and the time of the warm-up in a new process. Each shot and each session has the column "Ball" (`marked` or `plain`); the groups are the sets, thus a marked set is a group of its own. A plain session is played as before (no ball label, no club label). Example (the time of the marked shot at 0.5 m and 0.7 m, and a plain set for the comparison):

    uv run python -m flopshot.runner.livetime --set spin-placed --set full-irons --profile measured --note "no other program"

**Live against offline (issue #325).** With `--compare` the tool does not make the report of issue #93. It measures the calculation of the same records live and offline, in turn, to find why a shot is slower in the live analysis. It sends nothing to OpenGolfSim. The two commands for the issue (PowerShell, in the folder `software\host`). Start with the short one: only the marked set, and the variants that matter most:

    uv run python -m flopshot.runner.livetime --compare --set spin-placed:12 --profile measured --variants "live,offline,live-app-process,live-blas1,offline-blas1" --note "no other program"

The full one, with a plain set and all the variants:

    uv run python -m flopshot.runner.livetime --compare --set spin-placed:12 --set full-irons:12 --profile measured --note "no other program"

**The duration.** The computer must be idle for the full time: start no other program and do not use the computer. A measured run (3 sessions of 12 shots, 2 rounds, the 5 variants of the short command, a shot each 4 s) took 26 minutes on a cloud container with 4 cores. From this, the short command (2 sessions: 0.5 m and 0.7 m) takes approximately 20 minutes, and the full command (all 10 variants) approximately 50 to 70 minutes. The first run also renders the sets, which takes more time. These two times are estimates: another computer has other times.

Each variant of each round runs in a new Python process. The first live run of a session writes the played records; the offline variants calculate these records with the same functions of the live analysis and write no file into the session. The first shot of each process does not count. The even rounds have the reversed sequence. OpenCV has one thread in each variant, also in those without an app: each process first does the start step of the app that sets it (issue #604).

| Variant | What runs |
| --- | --- |
| `live` | The app plays the session, a shot each `--every` seconds (default with `--compare`: 4) |
| `offline` | No app, the records one after the other |
| `live-app-process` | As `live`, the calculation in the process of the app and not in the worker processes (as before issue #571) |
| `offline-pause` | As `offline`, with the pause of `live` between two records (an idle processor before the calculation) |
| `app-threads` | As `offline`, in a process with a started app that gets no shot (the threads of the app) |
| `live-sim-loop` | As `live`, but the simulated controller keeps its fast loop (each 2 ms) during a calculation, as before issue #325 |
| `live-blas1`, `offline-blas1` | As `live-app-process` and `offline`, with one thread in the BLAS library (the worker processes of `live` always have one) |
| `live-workers1`, `offline-workers1` | As `live` and `offline`, the spin step without its thread pool |

Options: `--rounds N` (default 2), `--variants NAMES` (names with commas; `live` and `offline` always run), and `--set`, `--sessions`, `--every`, `--output`, `--note` as above. The report is `live-compare.md` and `live-compare.json` in the output folder; the text is also on the console. It has the time of the calculation, the difference from `offline` for the same record, the times of the parts (the detector, and the parts of the spin step), the processor time of the threads of the app and the numbers of the BLAS threads and of the OpenCV threads. "Different results" counts the shots whose values are not the same as offline, only for the same record files, thus not for the other live runs ("-"). The exit code is 1 if the run was stopped or if the tables were not made. The tool refuses an output folder that already has a comparison.

- **Missing shots.** The line "Result" tells `COMPLETE`, `SHOTS ARE MISSING` or `STOPPED`. A shot is missing if it has no result `ok` or `partial` (the analysis failed, or the shot is lost), or if the app halted it. The report gives the numbers for each session and variant, and the warnings and the errors of the app. A missing shot is not in the medians: a failed analysis is fast.
- **The data stays.** The tool writes the measured data into `live-compare.json` before it makes the tables. If a table cannot be made, a message tells it, and the data is in the file (`jobs`).
- **Two sessions with the same name** (for example the same set with two counts) are two sessions in the report. Their names get the number of the session in the run and the number of its shots.
- **The processor time.** For the variants with the worker processes (`live`, `live-sim-loop`, `live-workers1`) the column "CPU" is the processor time of the two workers, and the time of the threads of the app is not a part of it. For the other variants it is the processor time of the one process, with its threads. The report of issue #93 (without `--compare`) also has the two values apart: "This process (cores)" and "Analysis workers (cores)".
- **The threads of the app.** The time of a thread is the sum over all the counted shots divided by their number. Windows counts this time in steps of approximately 15.6 ms: there, one shot tells nothing, and with few shots a small value (or no value) is not exact. The threads `sim-...` are the simulated controller: the real app does not have them.

How to read the differences (the report has the same text):

- `offline-pause` minus `offline` is the effect of the pause between two shots (an idle processor before the calculation). In `live` the processor is not idle there: the app does the work of the shot itself (the frames, the write and the read of the record) directly before the calculation.
- `live-app-process` minus `live` is the gain of the worker processes (issue #571). `offline` calculates in one process with the threads of BLAS, of the detector and of the spin step, as `live-app-process`: `live` can be faster than `offline`.
- OpenCV has one thread in each variant, as in the app (issue #604): it is not a cause of a difference. In a report from before that change it had more threads in the variants that calculate outside the worker processes: do not compare their times with a new report.
- `app-threads` minus `offline` is the effect of the threads of the app. `live-sim-loop` minus `live` is the effect of the fast loop of the simulated controller (only in this tool). `live-app-process` minus `offline-pause` is the rest of the live path.
- When a variant with one BLAS thread or without the pool has no difference between live and offline, but the usual variants have one, these threads are a part of the cause.
- When one BLAS thread makes live AND offline faster, the threads of the calculation compete for the processor (more on a busy computer). Then a limit of the BLAS threads is a gain for both paths, but it is not the cause of a difference between live and offline.
- One BLAS thread can change the last digits of a result (the column "Different results").
- Look at the median of each round: when the rounds do not agree, the difference is not conclusive.

**The loop of the simulated controller (issue #325).** The simulated controller runs in the process of the tool, and its loop runs each 2 ms. Each turn needs the lock of the Python interpreter that the calculation also uses. The real app has no simulated controller in its process. Thus the loop now runs each 20 ms while a calculation runs. The measured effect (a cloud container with Linux and 4 cores, no other work, 22 shots for each number):

| Session | `live` against `offline`, the same record | `live-sim-loop` against `offline`, the same record |
| --- | --- | --- |
| `spin-placed` 0.5 m (marked) | +18 ms | +166 ms |
| `spin-placed` 0.7 m (marked) | +53 ms | +114 ms |
| `full-irons` 0.5 m (plain) | +166 ms | +78 ms |

Thus the fast loop makes the calculation of a marked shot approximately 60 ms to 150 ms longer. The thread `sim-controller` uses 61 ms to 63 ms of processor time in one calculation of a marked shot with the fast loop, and approximately 10 ms with the slower loop. For the plain session the two rounds do not agree: not conclusive. This effect does NOT explain the 0.4 s to 0.8 s of issue #325, and there is no measure on Windows. The report of the time test has a line that tells the slower loop. A report without this line is from before the change, and its stage 5 and its total contain the effect: do not compare the two reports without this difference.

The tool has no hook in the app. Stages 1, 2 and 7 use the public events of the app. For the stages 3 to 6 the tool puts a wrapper around two functions of the `LiveAnalysis` object of its own app (`_one` and `_submit_write`). The wrappers take times; the wrapper around `_one` also makes the loop of the simulated controller slower during the job (see above). `analysis.json` has no new field. The report also compares its times with the file: `created_utc` minus `times.impact_utc`.

**How to read the report.** The top gives the result word, the computer (processor, cores, memory, system, Python; no name of the computer or of the user), the load of all the processor cores during the run, your note, the commit and the versions of the analysis. Then:

- **A shot has shot data only if the result word of its analysis is `ok` or `partial`.** A shot with the result `failed`, with a result that was not written, or without a result event has no shot data. Such a shot never passes, also when it was fast (a failed analysis can take less than 0.1 s).
- The result words, for a group and for the report:

  | Word | Meaning |
  | --- | --- |
  | `PASS` | Each shot has its shot data in less than 2 s. |
  | `ABOVE TARGET` | Each shot has shot data, but one shot or more has it at 2 s or more. Exactly 2.000 s is "2 s or more"; the time is not rounded for this comparison. |
  | `SHOTS WITHOUT SHOT DATA` | One shot or more has no shot data. |
  | `NO SHOT DATA` | No shot has shot data. For example: the app did not arm the strobe (less than 2 GB free on the disk), and it halted each played shot. |
  | `NO COUNTED SHOT` | Only for the report: each shot is in the group "slow wedge shots". |

- The table "Groups": one row for each set, and the row "slow wedge shots". Each row has the number of shots, the result words of the analysis, the number of shots without shot data, the median, the 90th percentile and the largest total time (of the shots with shot data), the number of shots at 2 s or more, and the result word of the group.
- **The slow wedge shots are shown apart, and they do not count for the result word.** If a slow wedge shot has no shot data, the line "Result" at the top tells it. A shot is in this group if the club of the source record is a wedge (`PW`, `GW`, `SW`, `LW`) and its ball speed is below 1.05 times the ball diameter divided by the flash interval (25.6 m/s with 1750 µs). Below the ball diameter divided by the flash interval (24.4 m/s) the ball images of two flashes touch; the margin is for a path that is not parallel to the image and for the blur. Then the detector uses the fit of ball images that overlap, which takes more time (vision design, section 7.3, step 12). The speed is that of the analysis result if it has one, else that of the truth. The owner accepted this time for now (issue #253 makes the fit faster).
- A table of the stages for each group (median, 90th percentile, largest, in milliseconds).
- The shots at 2 s or more. Then the shots without shot data, each with its result word, the reason, the halt of the played shot (if the app stopped the strobe or did not arm it) and the shortened error text of the analysis.
- The number of shots that waited for the analysis of the shot before, the warnings and the errors of the app (also the number of played shots that the app halted), and all the shots.
- If the run was stopped (Ctrl+C or an error), a line at the top tells the cause and how many shots of the run were measured.

A number from another computer than the capture computer is not the result of the milestone.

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
| `--backend MSMF` | The OpenCV backend to probe (`MSMF`, `DSHOW` or `ANY`). Repeat the option for more backends. Default on Windows: `DSHOW` only (see "Camera models" below). Default on other systems: `ANY`. Give `--backend MSMF` only to examine Media Foundation. |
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

For each camera and for each OpenCV backend (default: DSHOW only), the probe:

1. Finds the cameras and their USB identification (DirectShow, Media Foundation and PnP). Two cameras of the same type have the same name. The identification is the USB serial number if the camera has one. If not, it is the USB port.
2. Makes sure that each OpenCV index opens the correct camera. It changes the brightness of the camera through OpenCV by one step, reads it through the device, and sets it back.
3. Reads the list of the modes that the camera reports.
4. Opens the camera in each mode and measures the frame rate, the interval jitter and the lost frames. The exposure is manual and fixed (2^-8 s = 3.9 ms) during these measurements. Thus the frame rate does not depend on the light.
5. Records what OpenCV gives back: the size, the data type and the channels of each frame. It tries to get the raw frame (`CAP_PROP_CONVERT_RGB` 0) and the other output formats (`CAP_PROP_FORMAT` with the FOURCC `GREY` or `YUYV`).
6. With MSMF, records the format that the camera sends in each mode (MJPG or YUY2). MSMF selects the camera format by the size and the frame rate only. Thus a request for YUY2 can give MJPG. The summary shows the format after `native`.
7. Reads the camera controls, sets the manual exposure and the gain, and measures the change of the image brightness.
8. Sets the trigger mode (the trigger flag of the "Focus" control, see "Camera models" below), makes sure that the frames stop, and sets the stream mode again.

Before step 2, the probe finds the meaning of the "Focus" flag for the camera: from the table of the camera models, or by a measurement for a camera of an unknown model (see "Camera models"). It sets the flag that stops the frames only in step 8 and in that measurement.

The probe keeps the sample images as the camera sends them. It does not turn them (the rotation setting of the capture app does not apply to the probe). The summary has a note about this.

Then it opens the two cameras at the same time and measures the frame rate of each.

### The camera settings after the probe

- The probe records the settings of each camera before it starts. At the end, it sets them again. It does this also after an error or after Ctrl+C.
- With `--no-device-access`, the probe cannot read the settings before it starts. Thus it cannot set them again. At the end, it sets only the automatic exposure and the stream mode through OpenCV (DSHOW first, then MSMF). The gain stays at the last value of the gain test. If necessary, set the gain again in AMCap.
- At the end, the probe sets the stream flag of the camera model on "Focus" (stream mode), also after an error or Ctrl+C. The summary shows it, for example "Focus Manual stream mode=yes" for a 0C45:636D camera. Without device access it shows "Focus not known (no device access)". If the process is killed, the probe cannot do this: see the next item.
- If a camera does not give an image after the probe, disconnect the camera and connect it again. Or open AMCap, select Options, Video Capture Filter, Camera Control, and set the stream flag of "Focus": for a 0C45:636D camera, clear the "Auto" box; for a U20CAM-9281M (32E4:9281), set the "Auto" box. Close AMCap before you start FlopShot or the probe.

### Camera models

The cameras select the stream mode or the trigger mode with the flag (Auto or Manual) of the UVC control "Focus". The meaning of the flag is a property of the camera model. The software keeps it in one table (`flopshot/cameras/models.py`), by the USB VID:PID of the camera:

| VID:PID | Camera | Stream mode | Trigger mode | Source |
| --- | --- | --- | --- | --- |
| 32E4:9281 | Innomaker U20CAM-9281M | Focus Auto | Focus Manual | Datasheet, section 3.1. Not measured. |
| 0C45:636D | "USB Camera" (the cameras of the owner) | Focus Manual | Focus Auto | Measured on 11 December 2026. The trigger mode is not proven with a trigger signal. |

Measured on 11 December 2026 with the two 0C45:636D cameras, OpenCV CAP_DSHOW, 1280 x 800 MJPG at 30 fps:

- Focus Manual: a live picture, approximately 31 frames each second.
- Focus Auto: no frames. Each read waits 1 s (the read time limit of DirectShow) and then gives an empty frame: all pixels 0. The software does not count an empty frame as a frame.
- "Focus Auto is the trigger mode" is a conclusion from "no frames". A test with a trigger signal must prove it.
- CAP_MSMF (Media Foundation) gave no frames from these cameras (error -1072873821, that is 0xC00D3EA3). On 30 December 2026 we found the cause: another program had the camera. It is not a limit of Media Foundation. The probe uses DirectShow by default on Windows; MSMF stays available with `--backend MSMF`. The capture app uses its own Media Foundation reader in stream mode, and DirectShow in trigger mode (`--camera-backend`).

A camera of an unknown model: the software does not guess.

- The probe measures the meaning. In the first mode of its plan, with DSHOW, it sets Focus Auto, then Focus Manual, and counts the frames for 2 s with each flag. If exactly one flag gives frames, that flag is the stream flag. The summary shows the result ("Focus flag: ... from the measurement of the probe"). If both flags or no flag give frames, there is no result: the probe does not do the trigger check, and at the end it sets the flags that Focus had at the start.
- The capture app (`flopshot`, `flopshot-record`) does not open the camera. Its message names the VID:PID. Give the stream flag with the option `--camera-stream-focus auto` or `--camera-stream-focus manual` (the result of the probe), or add the model to the table. The option applies only to a camera of an unknown model: for a camera of the table, a value that differs from the table is refused.

## Camera calibration (flopshot-calibrate)

**The procedure** is on the page `Camera calibration` of the app (page `Setup`, step 4), with the light of the strobe (issue #528):

1. Start a session with the two cameras in stream mode (firmware 0.8.0 or later). Switch the tee watch on with its watch flashes.
2. Select the file `board.json` of your board, and give the measured sizes of the squares and the markers.
3. Optional, before the pictures: set the focus on the page "Focus of the lenses" (Tools, "Focus of the lenses..."). Its button starts the step and arms the strobe.
4. Arm the strobe (key R), then push "Start". Hold the board 0.3 m or more from the unit, and keep 100 mm or more between the emitters and the eyes. The display tells when to hold the board still and when to move it. No key is necessary for a pose.
5. The app calculates when the pictures are enough, and uses the result immediately. Then do the session calibration.

[Camera calibration](../docs/calibration.md), section 5.5, gives the details.

The command `flopshot-calibrate` makes the board and calculates again from a folder of pictures (issue #75). Its part `capture` needs a continuous 850 nm lamp and is not a part of the procedure. [Camera calibration](../docs/calibration.md) gives the method, the board, the pictures, the limits and the safety rules.

    uv run flopshot-calibrate board --out board
    uv run flopshot-calibrate capture <new folder> [--rotation-a 180] [--rotation-b 180] [--square-mm 17.95]
    uv run flopshot-calibrate solve <folder> [--exclude pair_0007]

1. `board` writes `board.svg`, `board.png` and `board.json`, with a label of the board numbers (`--grip-mm` adds white areas to hold the board). Only the SVG has an exact scale (1 unit = 1 mm). The command refuses a board that the tool cannot use and warns when the sheet is larger than the print bed (`--bed-mm`, default 220 x 220). Make the board flat (0.05 mm or better, on a stiff flat backing), then measure a row of squares with calipers and give the measured sizes (`--square-mm`, `--marker-mm`) to `capture` and `solve`. The print method: [camera calibration](../docs/calibration.md), section 3.2.
2. `capture` opens the two cameras in stream mode (YUY2, 1280 x 800, 10 frames each second). Close the capture app first. Connect the two cameras to two different USB host controllers: 1280 x 800 uncompressed on both cameras needs two controllers. Hold the board still for each picture and move it between the pictures. The console tells the state of each camera and what is missing. The capture stops when the pictures are enough (approximately 20 pairs and a trial calculation that accepts them), then it calculates. A camera that gives no frame for 10 s (`--no-frame-seconds`) stops the capture with the probable causes; then use `flopshot-camera-probe`.
3. `solve` calculates again from a folder of pictures (`<name>_a.png`, `<name>_b.png`), for example without a bad picture (`--exclude`).

The result is `camera_calibration_<calibration_id>.json` in the folder (shot record format, section 6.6): a second calculation gives a second file. Its status is `ok`, `warning` or `refused`, with the reasons. Exit status: 0 ok or warning, 3 refused, 1 error of the input (a file, a camera), 2 bad argument, 130 Ctrl+C during the calculation.

- The calibration is provisional unless `--optics final --filters-installed --focus-locked`. The infrared filters are now fitted: with the focus locked, do the calibration with these options to get a final calibration.
- The calibration is valid only for the rotation of each camera at the pictures. Without `--rotation-a` and `--rotation-b`, `capture` uses the rotation that the capture app stored.
- For `capture` only: disconnect the USB-C power supply of the strobe board. The command does not talk to the controller.
- `--store` (with `solve` or `capture`) also keeps a result that is not refused in the calibration store of the app and makes it the active camera calibration. The page `Camera calibration` of the app does the same from a folder of pictures. The store and the rules for its use: [camera calibration](../docs/calibration.md), section 10.1.
- The analysis (`--calibration real`) and the session calibration do not use a camera calibration for frames of another rotation or another image size: the analysis of such a record fails with the reason.

## Data folder

The app keeps the sessions in the data root. The default data root is `%USERPROFILE%\FlopShot\data`. The settings can give a different folder. [The shot record format](../docs/shot-record-format.md) gives the folders and the files.

- Do not put the data root in a folder that OneDrive (or a different sync program) synchronises. For example, do not use `Documents` or `Desktop` if OneDrive backs them up. The sync program opens the new files, and Windows then refuses the rename of the record folders.
- Use a data root path of 150 characters or less. The app shows a warning for a longer path, because Windows can refuse long file paths.
- The app writes each new record into a folder with the extension `.partial`. When all the files are complete, the app renames the folder. Do not open or change the files in a `.partial` folder. If Windows refuses the rename, the app shows a warning with the record and the cause, continues with the next shots and tries the rename again, at least each second. The shot data of this shot comes after the rename. A message tells when the rename is done. When the start-session window looks for the sessions with no end, and when the app opens the session again, the app completes the `.partial` folders that have a complete `shot.json` or `missed.json`.
- An open session has a lock (`session.lock`). A second app cannot open the same session.
- The app gives the record number when the record starts. It does not use a number again. Thus a gap in the numbers is possible.
- Do not change the files of a record. Only the app changes `labels.json`.
- The app shows a warning when the free space on the disk of the data root is less than 10 GB. It does not arm the strobe when the free space is less than 2 GB. These limits use the GB unit of Windows Explorer (1024 x 1024 x 1024 bytes).
- To read a session in Python, use `flopshot.storage.read_session` and `flopshot.storage.read_record`.
- For programmers: while a session is open, the storage writer (`flopshot.storage.StorageWriter`) writes the records, `labels.json`, `session.json` and `events.jsonl`. The link package writes `link.log`. Give it the records, the `labels.json` changes (`submit_labels`), the `session.json` changes (`submit_session_update`) and the events (`submit_event`). It calls the result callback in its own thread. Do not call `wait_idle` or `close` in the result callback: the writer thread would wait for itself. Close the writer before `Session.end`, and do not call `Session.end` in the core thread.

## Dataset tools

The package `flopshot.dataset` reads the sessions of the data root. The shot browser of the app (menu item "Shot browser") uses it. The design is in [the capture app design](../docs/capture-app-design.md), section 16.

- **Index.** `DataIndex(data_root)` lists the sessions and a summary of each finished record. It reads only the JSON files, not the images. It ignores the `.partial` folders and skips a damaged record (`problems`). Each shot record has its shot data: the best analysis result of the record (`RecordSummary.analysis` and `RecordSummary.shot_data`; module `flopshot.dataset.analysis_index`). A record without a result, or with a damaged result file, stays in the index. `refresh` finds a result that the analysis wrote after the record. `Filter` and `apply` select records.
- **Labels.** `Editor` changes `labels.json` of one record or of many records, with undo. "Mark as bad" sets the report `bad_capture`. The editor never deletes a file. It does not change a session that another app has open. A record of the session that the app records goes through the core.
- **Statistics.** `stats_by_session` gives the counts of each session (the same counts as the box "Session" of the page `Setup`). `SessionStats.shot_data` gives the shot data of the shot records: the results `ok`, `partial` and `failed`, the records without a result, the results from one camera, and for each key the number of measured and of estimated values and the mean and the sample standard deviation (divisor n - 1) of the measured values. The CSV columns are `results_ok`, `results_partial`, `results_failed`, `results_none`, `results_one_camera` and, for each key (for example `ball_speed_mps`), `<key>_measured`, `<key>_estimated`, `<key>_mean` and `<key>_sd`. A cell of `_mean` or `_sd` is empty when there are not sufficient measured values. The units are the units of the files: m/s, degrees, RPM. `write_csv` writes one row for each session. `write_report` writes an HTML page with charts. The default folder is `<data root>\reports`.
- **Export.** `export_manifest` writes `manifest.jsonl` and `export.json`, with or without a copy of the record folders. [The data set export](../docs/dataset-export.md) gives the format. Each manifest line has the shot data of the record (`analysis`: `result`, `run`, `origin`, `analysis_version`, `cameras_used`, `flags` and, for each key of `shot`, `value`, `status` and `confidence`) and the paths of its analysis result files (`files.analysis_json`, `files.analysis_files`). The export never changes the data root. On the disk of the data root, a copy must leave 10 GB free.

To measure the time of the index for 50 sessions of 500 records, do the command (the last number is the number of read threads; the shot browser uses 4):

    uv run python tests/bench_dataset_index.py 50 500 4

## Synthetic sessions and the benchmark

The vision plan (`../docs/vision-plan.md`, Vision 2) gives these tools. **Synthetic shot data proves the calculations only** (vision plan, section 7): the images and the truth come from a model.

### Make a synthetic session (flopshot-synth)

    uv run flopshot-synth session <data root> --seed 7 --shots 5 --distance 0.6

The command writes one new session folder of full swings with random shot data, in the shot record format. Each shot has 8 flashes, 1750 µs apart, 2 before the launch and 6 after it (`--flashes-before`, `--flashes-after`, `--flash-period`). `--flash-period` must be in the firmware range of `flash_period_us`, 401 µs to 100 000 µs; the pattern must also obey the strobe rules of the firmware (16 flashes or less, a gap of 400 µs or more after each flash, all flashes in 500 ms). The cameras are the rig of the model (camera B parallel to camera A, `--baseline` 0.10 m), not the decided arrangement: the shot sets with the profile `study` have the decided arrangement. Each record has the file `truth.json` (shot record format, section 13). `session.json` has the synthetic mark. The same arguments give the same files. Do the command `uv run flopshot-synth session --help` for all the options. For a quick run, `--scale 0.25` makes images of 320 x 200 pixels.

**More processor cores (`--workers`).** The renderer uses one processor core (NumPy, no GPU). `--workers N` renders the records of the session in `N` worker processes at the same time; `--workers auto` uses the number of processor cores less one, at most 4. The default is `auto`. `--workers 1` renders all in one process. The environment variable `FLOPSHOT_SYNTH_WORKERS` changes the default (the tests set it to 1). The largest value is 32 (a process pool on Windows can have 61 workers at most, and more workers than processor cores do not make it faster); the command refuses a larger value before it makes the session. The files of a complete session are the same, bit for bit, for each number of workers: each camera of each record is one unit of work, and its noise seed comes from the seed of the record and the camera, not from a shared random generator. The records are written in their order by the main process. After an error (or Ctrl+C) the session stays open in both cases, with the records before the error complete, but the files are not the same: in one process the record of the error was started (its lines are in `link.log` and its `.partial` folder is there); with workers the frames come before the record starts, thus that record has no lines and no folder. If a worker process ends without a result (for example no memory), the command shows a short message and stops; the session stays open. Each worker starts Python and NumPy again (1 s to 3 s) and uses memory: one worker that renders a full-size record with all the objects uses approximately 0.55 GiB (peak working set; peak commit approximately 0.77 GiB). Each worker uses one thread of the numeric library (BLAS), thus the workers do not compete for the processor cores. Use more than one worker for many records or for large images. Ctrl+C stops the workers.

The option `--unit` selects the cameras. The same seed gives the same shot data for each unit.

| `--unit` | The cameras |
| --- | --- |
| `nominal` (the default) | The rig of the model: the nominal lens (f = 1333.3 px, the image centre in the middle, no distortion), camera B parallel to camera A, `--baseline` (0.10 m) toward the target, the unit placed with `place_unit`. |
| `study` | The nominal lens in the arrangement of the shot set profile `study` (0.25 m between the cameras, each camera turned 11.8 degrees toward the other), placed as the study places it. Only the cameras and the placement come from the profile: the flashes come from the options of the command (`--flashes-before`, `--flashes-after`, `--flash-period`), not from the flash pattern of the profile `study`. |
| `measured` | The measured unit of the owner (`flopshot.synth.measured`): the lens of each camera with its distortion (73 px to 138 px at the corners of the image) and the measured position of camera B (baseline 245.43 mm, camera A turned 11.66 degrees and camera B 10.73 degrees, 22.40 degrees between the optical axes). The values come from the stereo calibration of 12 December 2026 with the 850 nm filters and an infrared lamp, made with a rough script: `lens_calibrate.py` of commit `9225eff`, now in `software/tools/bench/archive`. The values with all their digits are in issue #219 (comment "The full values of the stereo calibration with the 850 nm filters, 12 December 2026"); issue #75 has the comparison with the calibration in room light. They are FIRST values: the camera calibration of the app will replace them. The unit is placed as the study places a rig (`place_rig`): the baseline level and along the target line, the mean direction of the two optical axes level, the left edge of the common view 0.08 m behind the tee. |

A new measurement changes the values in `flopshot/synth/measured.py` and the equal values in `flopshot/analysis/default_lens.py` (the default lens of the analysis without a camera calibration, [vision design](../docs/vision-design.md), section 11.4; a test compares the two copies), and also the values derived from them: the text of the row `measured` above (the distortion at the corners, the baseline, the turns of the cameras) and the expected values in `tests/test_synth_measured.py` (the values of the source, the baseline, the turns 11.66 and 10.73 degrees, the angle of 22.40 degrees between the axes, the limits from `t` and from the angle of the profile `study`, the undistorted radius at the corners). It also changes the images of the profiles `measured` and `measured-7` of the shot sets (`flopshot-synth sets`): make their `pixels` and `files` hashes of the manifest again on Linux, and the entry `profiles` of the manifest (it has the baseline and the source text). It does not change the profiles `default`, `study` and `study-7`.

For `--unit study` and `--unit measured`, the notes of `session.json` tell the unit: `setup` ends with `camera unit study` or `camera unit measured`, and `text` has the unit after the seed (for `measured` also the source of the values). With `--unit nominal` (or without `--unit`) the notes do not change. `truth.json` has no field for the unit: its rig has the cameras.

`--baseline` is only for `--unit nominal`. With `--scale`, the measured lenses scale with the image (the same view; the distortion coefficients do not change). `truth.json` keeps the rig with the lens of each camera (shot record format, section 13): `flopshot-analyse --calibration synthetic` and the benchmark then give the measured lens with its distortion to the analysis. With `--calibration none` the analysis uses its default lens, which is the measured lens: thus a session of `--unit measured` gets ball speeds near the truth also without a calibration (one camera, `estimated`), and a session of `--unit nominal` or `--unit study` gets wrong values. `--unit` does not change the shot sets of `flopshot-synth sets`: the sets have the measured unit as the profiles `measured` and `measured-7`.

### Make the shot sets (flopshot-synth sets)

    uv run flopshot-synth sets <output folder> [--set NAME] [--distance 0.5,0.6,0.7]
                               [--profile default|study|study-7|measured|measured-7|all]
                               [--size full|ci]
                               [--scale S] [--count N] [--workers N|auto]
    uv run flopshot-synth sets <output folder> --verify
    uv run flopshot-synth sets --list

The command makes the fixed shot sets of the benchmark (task V2-T4). The vision plan (`../docs/vision-plan.md`, section 4.8.1) gives the sets, their purpose, their counts and the tasks that use them. The sets come from fixed seeds: each run gives the same images. Do not put the images into the repository. Make them when you need them.

| Option | Meaning |
| --- | --- |
| `<output folder>` | The command writes each session into `<output>/<profile>/<set>/<distance>/`, for example `out/study/chips/0.50m/`. |
| `--set` | Only this set. Give the option again, or names with commas, for more sets. Default: all the sets. |
| `--distance` | The distances in metres, with commas. Default: `0.5,0.6,0.7`. The key and the folder of a session have the distance with two decimals. Thus the command refuses two different distances that are the same with two decimals (for example `0.5,0.501`): it stops with the exit status 2 and writes no session. A distance that is given two times is used one time. |
| `--profile` | The camera arrangement and the flash pattern. `default`: the rig of the model and the pattern of 3 flashes, 1500 µs apart (the firmware default until 12 December 2026). The name stays, but this profile is not the default. `study` (the default; the owner tests this pattern first): the arrangement that the owner decided on 10 December 2026 (0.25 m between the cameras, each camera turned toward the other) and the pattern that the camera geometry study selects (8 flashes, 1750 µs apart, 2 before the impact and 6 after it). `study-7`: the same arrangement and the alternative pattern (7 flashes, 2000 µs apart, 2 before and 5 after). `measured`: the measured unit of the owner (the row `measured` of `--unit` above: the lens of each camera with its distortion and the measured position of camera B, placed as the study places a rig) and the pattern of `study`. `measured-7`: the measured unit and the pattern of `study-7`. `all`: the five profiles. Each pattern is in the range of the exposure calculation of `../../docs/safety.md`, section 2.4. The profiles `default`, `study` and `study-7` have the nominal lens: one lens without distortion for the two cameras. |
| `--size` | `full` (the default): the counts of the benchmark, 1280 x 800 pixels. `ci`: 1 to 3 shots for each set and distance, 320 x 200 pixels. |
| `--scale`, `--count` | Another image scale (more than 0 to 1) or another count (shots; sessions for the moved sets). The manifest has no hashes for such a run. |
| `--workers` | The number of processes that render the images: a number from 1 to 32, or `auto` (the processor cores less one, at most 4). Default: `auto`, or the value of the environment variable `FLOPSHOT_SYNTH_WORKERS`. One pool of workers renders the records of all the sessions of the run. The sessions are written one after the other; while a session is written, the workers render the first records of the next sessions (at most the number of workers plus 1 records before their turn). Thus the time that the command shows for a session is the time from the end of the session before it. The files and the hashes of the complete sessions are the same for each number of workers; after an error, see `flopshot-synth session`, option `--workers`. |
| `--verify` | Check the sessions of the output folder. Make no sessions. |
| `--manifest` | The manifest. Default: the manifest of the package (`flopshot/synth/sets/manifest.json`). |
| `--write-manifest` | Put the hashes of the sessions of this run into the manifest. Only for the owner of the sets, after a change of the generator. |
| `--list` | Show the sets with their seeds and counts. |

**The measured profiles** (`measured`, `measured-7`; issue #219). The sessions of these profiles have the images of the real lenses: each camera has its own lens with its distortion, and the image centre is not the centre of the image. The values are only in `flopshot/synth/measured.py` (the stereo calibration of 12 December 2026 with the 850 nm filters; first values). The set names and the session names have `-measured` or `-measured-7` at the end (for example the set `chips-measured-7`, the session `chips-0.50m-measured-7`). The notes of `session.json` tell the camera unit and the source of the values, as for `flopshot-synth session --unit measured`. `truth.json` keeps the rig with the lens of each camera, thus `flopshot-analyse --calibration synthetic` and the benchmark give the measured lenses with their distortion to the analysis. The shots and the flash patterns of a set are those of `study` (for `measured-7`: of `study-7`), with two exceptions that depend on the view of the cameras: the flash patterns of `difficult-out` and the tee positions of `tee-offset` (up to 3.5 mm different) are not exactly those of the study profile. In the manifest, the entry of these profiles in `profiles` has `cameras` and `unit` with the value `measured`, `unit_source` (the source of the values) and the measured baseline in `baseline_m`. The profiles are after the other profiles in the list of the profiles: the seed of a session has the index of its profile, thus the seeds, the hashes and the images of `default`, `study` and `study-7` did not change (the test `test_the_first_three_profiles_do_not_change`). Add a new profile at the end of the list.

The file `<output>/sets.json` (the index) lists each session that the command wrote, with its hashes and the time to make it. A session that the index has is not written again. Thus a run that stopped continues when you do the same command again. Before the command writes a session, it looks for a folder of that session that is not in the index (a run that stopped during the session, or a complete session that the index does not have). If it finds one, it stops with the exit status 1 and makes no second folder: remove the folder that the message names, then start again. The check is only for the sessions that the run must write: the command does not tell about an extra folder of a session that is in the index. A session of another size or count in the same output folder is in the index with its own key, thus it does not stop the command: the new session gets a folder with a number at the end (for example `-2`).

**Old folders:** the sets of a program before analysis version 0.13.0 have the microphone 1.0 m from the ball, not at its place on the unit (issue #335). The images are the same, but `mic_us` in the old records is later: 0.8 ms to 1.6 ms in the `ci` sets, and 0.6 ms to 1.6 ms in the `full` sets. The command and `flopshot-benchmark-v4` do not find this (the hash `spec` did not change): remove such a folder and make the sets again.

If you remove a session folder by hand (for example after `--verify` shows a failure), the same command makes the session again. The command first removes the old entry of that folder from the index, also if the entry is for another size or count. Thus the next run also finds this session if the command stops before the session is complete. The entries of the other sessions stay in the index: `--verify` reports each entry that has no session folder.

**Hashes.** The command keeps three hashes for each session:

- `spec`: the specification of the session (the set, the profile, the distance, the scale, the seed and all the shot data). It is the same on each computer.
- `pixels`: the pixels of the images (not the PNG bytes).
- `files`: all the files of the session (without the session lock). For each file it uses the exact bytes, but for `truth.json` it uses the JSON data with each floating-point number rounded to 6 decimals (and -0 as 0). The files include the version of the program.

`truth.json` is rounded because NumPy calculates matrix products with OpenBLAS, and OpenBLAS uses different machine code for each type of processor. The last digits of the numbers in `truth.json` are thus different on two Linux computers with different processors, although the images are the same (issue #396). The rounding hides almost all of these differences.

The rounding does not hide each difference. A value that is very near a rounding limit (for example 0.1234565) can round up on one computer and down on another computer, also when the difference is much smaller than the sixth decimal. Then `files` of that session is different, although `pixels` is the same, and `--verify` shows "files: differ from the manifest" for that session. This is not probable for the `ci` size, but it is possible for the `full` size. An estimate for all the sets on one other type of processor: approximately 0.01 such values in the `ci` sets (375 records) and approximately 0.4 in the `full` sets (17 550 records), from before the sets `difficult-player` and `full-scene` (now 420 and 19 800 records). The estimate comes from a small sample (the review of issue #396): 10 records of the `ci` size on two types of processor, where the largest difference was 2.7e-12.

If `--verify` shows this, look at `spec` and `pixels` of the session. If they are the same as the manifest, only `files` of one session differs, and the computer has another type of processor, it is most probably this case: do not write a new manifest for it. If `files` differs for many sessions, look for another cause.

The index also has `bytes`: the exact bytes of all the files, `truth.json` included. `--verify` uses it to find each change of a file after the run. It is not in the manifest. An index of a program before issue #396 has no `bytes`, and its `files` has the exact bytes: `--verify` can check such a folder, but `--write-manifest` refuses its hashes. To make the sessions again, remove their session folders from the output folder (the message gives the folder of the first one), then do the same command again; or use a new output folder. The same command alone does not make them again, because the index has them. The manifest has the format version 2 since this change; the program refuses a manifest of version 1.

NumPy can calculate `sin`, `exp` and `sqrt` with different machine code on Windows and on Linux. One bit of difference can change one grey level. This is not proved to be the same. Thus the manifest keeps `pixels` and `files` for each platform (for example `linux-x86_64`), with the versions of the program, NumPy and OpenCV. `--verify` compares `spec` always, `pixels` if the manifest has the platform, and `files` if the manifest has the platform and the same program version. If a `truth.json` is not valid JSON, the session fails and the line tells the path of the file. The manifest has `pixels` and `files` for the `ci` size only. For the `full` size it has only `spec`. A run on a platform that the manifest does not have shows "the manifest has no hash for ...": this is not a failure.

Time to make the sets (one process on the build computer of issue #166, 2 cores):

| Size | Profile | Time |
| --- | --- | --- |
| `ci` | `default` | 19 s for all the sets at the three distances (42 sessions, 75 shots) |
| `ci` | `study`, `study-7` | 44 s, 39 s (75 shots each) |
| `full` | `default` | approximately 1 hour 50 minutes (96 sessions, 3 510 shots). The sets without the club head as before (approximately 96 minutes on the build computer of task V2-T4), `club-cover` approximately 10 minutes and `two-images` approximately 9 minutes for each distance. |
| `full` | `study` | approximately 3.5 hours (3 510 shots), estimate from samples. `club-cover` approximately 28 minutes and `two-images` approximately 16 minutes for each distance. |
| `full` | `study-7` | approximately 3 hours (3 510 shots), estimate from samples |
| `ci` | `measured`, `measured-7` | Approximately 1.4 times the time of `study` and `study-7`. Measured on another computer (a cloud computer with 4 cores, one process, 13 December 2026, issue #219): `measured` 54 s and `measured-7` 49 s; on that computer `study` 39 s, `study-7` 36 s and `default` 19 s. |
| `full` | `measured`, `measured-7` | Not made. Estimate: 1.5 to 2 times the time of `study` and `study-7` (3 510 shots each). Samples on the cloud computer, 1280 x 800, one process, `measured` / `study`: a full swing 1.5 s / 0.9 s, a shot of `difficult-glare` 5.1 s / 3.2 s, of `club-cover` 15 s / 14 s, of `two-images` 19 s / 8 s. |

The counts and the times of this table are from before the sets `difficult-player` (issue #415) and `full-scene` (issue #416). With them, a profile has 102 sessions and 3 960 shots of the `full` size (19 800 shots for the five profiles), and 48 sessions and 84 shots of the `ci` size. Estimate for the 150 shots of `difficult-player` of the `full` size: 5 to 7 minutes (a shot with a background, below). A shot of `full-scene` (club head, player and background, profile `measured`, 1280 x 800) takes approximately 26 s in one process on the cloud computer of issue #416 (4 processors, with 3 other processes of the same run): the 100 shots at 0.7 m took 2637 s (measured with the first seed of the set, 72112, before the merge with `difficult-player`).

A full swing takes approximately 0.7 s to 1.2 s. A shot with a background takes 2 s to 2.8 s. A shot with the club head takes approximately 6 s (`default`), 15 s (`study-7`, 7 flashes) or 17 s (`study`, 8 flashes) in `club-cover`, and 5 s to 10 s in `two-images`. The club head is the largest part of the time: its image is large, and each pixel near it is cast at 8 times in each flash (the motion blur). A measured profile takes more time for each pixel: the ray of a pixel of a lens with distortion comes from an iteration (`CameraModel.undistort`).

With `--workers` the time decreases, but less than the number of workers: each worker starts Python again, and the main process writes the files of all the sessions, one after the other. A measurement on a computer with 8 cores that another program kept at 100 % load (before the look-ahead over the sessions and the limit of one BLAS thread for each worker, issues #380 and #374; 12 shots of the size `ci`: `--set club-cover,full-irons,chips --count 4 --distance 0.6`): 62 s to 64 s before this option, 49 s to 60 s with `--workers 1`, 32 s to 40 s with 2 workers, 26 s to 32 s with 4 workers. The images were the same in each run.

#### The `full` hashes on Windows (issue #169)

The manifest has the `pixels` and `files` hashes of the `ci` size on Linux only. The owner makes the hashes of the `full` size on the Windows computer. Do these steps in PowerShell, from the folder `software\host` of the repository, on a branch for the change:

1. Get the code of the main branch and the packages:

       git switch main
       git pull
       git switch -c sets-full-hashes-windows
       uv sync --locked

2. Make the `full` sets of the profiles and write their hashes into the manifest. `--profile all` makes the five profiles (19 800 shots). The output folder must be outside the repository and must have 22 GB or more of free space (approximately 0.6 MB for each shot, and 1.1 MB for a shot with a background):

       uv run flopshot-synth sets C:\flopshot-sets --size full --profile all --write-manifest

   The profiles `default`, `study` and `study-7` (11 880 shots, 10 GB) take approximately 8 to 9 hours on a computer with 2 cores (`default` approximately 2 hours, `study` approximately 3.5 hours, `study-7` approximately 3 hours). The profiles `measured` and `measured-7` (issue #219) were not made at the `full` size on that computer: the estimate is 1.5 to 2 times the time of `study` and of `study-7` (5 to 7 hours and 4.5 to 6 hours). These times do not include the sets `difficult-player` and `full-scene`: each profile also has 150 and 300 shots of them (the time of a shot: see above). A faster computer takes less time. Make sure that the computer does not go to sleep. To make one profile at a time, use `--profile default`, then `--profile study`, `--profile study-7`, `--profile measured` and `--profile measured-7`, each time with `--write-manifest`. A profile that is not made keeps only its `spec` hashes in the manifest: this is not a failure.

   The command uses more than one process on a computer with 3 cores or more (`--workers`, default `auto`: the cores less one, at most 4). With 2 cores it uses one process. You can also make profiles at the same time: open one PowerShell window for each profile and do one command in each, each with its own profile and output folder, with `--workers 1` and without `--write-manifest` (for example `uv run flopshot-synth sets C:\flopshot-sets-study --size full --profile study`). Then the time is that of the longest profile (approximately 3.5 hours for `default`, `study` and `study-7`). When the runs are complete, do each command again with `--write-manifest`, one after the other: the sessions are in the index, thus the command only writes their hashes into the manifest. Do not write the manifest from two commands at the same time. Do step 4 for each folder.

3. If the run stops (Ctrl+C, a restart or an error), do the same command again. The sessions that the index `C:\flopshot-sets\sets.json` has are not made again. If the command says that a folder has a session that is not in the index, remove the session folder that the message names, for example:

       Remove-Item -Recurse -Force C:\flopshot-sets\study\club-cover\0.60m\<session folder>

   Then do the command again. The manifest gets the hashes of all the sessions of the index at the end of the run that completes.

   Sets that a program before issue #396 made must be made again before `--write-manifest`: remove their session folders, or use a new output folder.

4. Check the sets against the manifest. The last line must be "<n> of <n> sessions pass.":

       uv run flopshot-synth sets C:\flopshot-sets --verify

   `--verify` needs no other option: it checks each session of the index of the folder (`C:\flopshot-sets\sets.json`) against the files, the code and the manifest. It makes no sessions.

5. Commit only the manifest (not the images), push the branch and open a pull request:

       git add src\flopshot\synth\sets\manifest.json
       git commit -m "Add the full hashes of the shot sets on Windows"
       git push -u origin sets-full-hashes-windows

The manifest then has the platform `win32-amd64` with the versions of the program, NumPy and OpenCV. The `ci` hashes of Linux do not change. The `ci` hashes of the manifest were made on Linux with `--size ci` and `--write-manifest` (approximately 2 to 4 minutes for the profiles `default`, `study` and `study-7`).

**The `ci` hashes on Linux.** After a change of the generator, make the hashes of the profiles that changed. All the `ci` hashes of the manifest come from this command:

    uv run flopshot-synth sets <output folder> --size ci --profile all --write-manifest

For one profile, use its name (for example `--profile measured`). `--write-manifest` replaces the `pixels` and `files` hashes of the platform (`linux-x86_64`) for each session of the run. If the generator did not change, a run on another Linux computer gives the same hashes (but see the rounding limit of `files` in "Hashes" above): on 24 December 2026 (issue #396) the 210 `ci` sessions agreed with the manifest with the OpenBLAS code of three processor types (SkylakeX, Haswell and Sandybridge). On 26 December 2026 (issue #335: the microphone of the sets at its place on the unit) `mic_us` changed in each session, thus the `files` hashes of all 240 `ci` sessions were made again with this command. All the `pixels` and `spec` hashes stayed the same.

### Benchmark (flopshot-benchmark)

    uv run flopshot-benchmark <session folder>... [--out <report folder>] [--records 3-10]
                              [--analysis auto|empty|<module>:<function>]
                              [--write-results | --no-write-results] [--copy-to <folder>]
                              [--utc <time>] [--calibration-cases]

The command does the analysis on each shot record of the sessions. It compares each value with `truth.json` and writes a report. The design is in `../docs/vision-design.md`, section 12.5.

| Option | Meaning |
| --- | --- |
| `<session folder>...` | One or more session folders. The command ignores the `.partial` folders and the missed-shot records. A record without `truth.json` is not used: the report tells it. |
| `--out` | The report folder. Default: `benchmark-report` in the current folder. |
| `--records` | Only these record numbers, for example `3-10` or `1,4,7-9`. Default: all. |
| `--analysis` | `auto` (default): `flopshot.analysis.analyse_record` if it exists, else the empty analysis. `empty`: the empty analysis. `<module>:<function>`: a function with the signature of `analyse_record`. The empty analysis gives no values: each value has the status `none`. `flopshot.analysis.analyse_record` exists (Vision 4), thus `auto` gives the real analysis. The report tells which analysis it used. |
| `--write-results` | Write a result file into each record: `analysis.json`, or `analysis_<n>.json` if the record has a result (shot record format, section 12.2), with the origin `benchmark`. The default is to write with a real analysis and not to write with the empty analysis. |
| `--no-write-results` | Write no result files. |
| `--copy-to` | Copy each session into this folder first, and use the copy. The command writes only into synthetic sessions or into copies. A session that is not synthetic needs this option. |
| `--utc` | The time for the report and for `created_utc` of the result files (ISO 8601, for example `2026-12-21T10:00:00Z`). Without it, the report has no time, and the result files have the time of the computer. |
| `--calibration-cases` | Also run the synthetic cases of the session calibration and of the movement check (task V3-T8, issue #82; `flopshot.calibration.benchmark`), and add `calibration.csv` and its table to the report. The cases do not use the sessions of the command. They take some minutes. |

The command takes the session lock while it writes result files. It does not write into a session that an app has open. Exit status: 0 when the report is written (also if a target is not met), 1 when a session cannot be used or a file cannot be written, 2 for a bad argument.

Rules of the comparison:

- The targets are in one table: `flopshot.benchmark.targets.TARGETS` (from the "Complete when" of Vision 4, 6 and 8 in the vision plan). Ball speed 1 %, vertical and horizontal launch angle 0.5 degrees, club speed 3 %, spin rate 10 %, spin axis 3 degrees, each for 95 of 100 shots.
- M is the number of shots with a true value for the key. N is the number of shots inside the target. The target is met when N is 95 of 100 or more of M.
- Only a value with the status `measured` counts. A result from one camera only does not count (shot record format, section 12.8). A shot that does not count stays in M.
- The error is the value minus the truth. For a target in percent, the error is in percent of the truth. The difference of two angles is wrapped to −180 to +180 degrees.
- The report groups the shots by set, by distance (`geometry.distance_m` of `truth.json`) and by the club label. The set name is the text `set` of the synthetic mark in `session.json` if it is there (the shot sets of task V2-T4), else the session name.
- If the analysis gives ball centres, the report compares them with the truth circle of the ball image, and does the check of the reported uncertainty (vision design, section 7.3).

The same inputs give the same report bytes. The files contain no absolute path.

#### Report files

All CSV files are UTF-8, with a header line and the separator `,`. A number has 6 significant digits. An empty cell is a value that is not known. `yes` and `no` are true and false.

`shots.csv`: one row for each shot and each value.

| Column | Meaning |
| --- | --- |
| `set`, `session`, `record` | The set, the session folder name, the record number |
| `club`, `distance` | The club label (`(no club)` if none), the distance of the unit (for example `0.60 m`) |
| `key`, `unit` | The shot data key (shot record format, section 12.5) and its unit |
| `truth` | The true value from `truth.json` |
| `value`, `uncertainty`, `status`, `method`, `confidence` | The value object of the analysis (shot record format, section 12.4) |
| `cameras_used` | `a+b`, `a`, `b` or empty |
| `flags` | The names of the quality flags, with a space between them |
| `counts` | `yes` if the value counts for the target (status `measured`, two cameras) |
| `error` | Value minus truth, in the unit of the key |
| `error_pct` | The error in percent of the truth |
| `target`, `target_unit` | The limit of the target and its unit (`%` or the unit of the key) |
| `target_error` | The error in the unit of the target |
| `inside` | `yes` if the shot counts and the absolute `target_error` is less than `target`. Empty if the truth has no value. |
| `z` | The error divided by the uncertainty |
| `analysis_error` | The exception text if the analysis stopped, else empty |

`summary.csv`: one row for each group and each value. `group_kind` is `all`, `set`, `distance` or `club`. The columns `shots` (M), `measured`, `estimated`, `none`, `one_camera` (a value from one camera only), `failed` (the analysis stopped), `counted`, `inside` (N), `required` (the N that the target needs) and `result` (`pass`, `fail` or `no shots`). The error statistics of the counted values, in the unit of the target: `error_mean`, `error_sd`, `error_rms`, `error_p95_abs`, `error_max_abs`. The statistics of the error divided by the uncertainty: `z_mean`, `z_sd`. The estimated values apart: `estimated_count`, `estimated_error_rms`.

`centres.csv`: one row for each ball centre of the analysis. `camera`, `frame`, `flash` (empty for the ball at rest), `at_rest`. The truth circle `truth_x`, `truth_y`, `truth_r` and the image of the ball centre `truth_centre_x`, `truth_centre_y` (shot record format, section 13.2). The centre of the analysis `x`, `y`, `r` and its reported uncertainty `sigma_xy`, `sigma_r`. The errors `dx`, `dy`, `dr` (against the circle) and `dcx`, `dcy` (against the image of the ball centre). `zx`, `zy`, `zr`: the errors divided by the reported uncertainty. `in_contact`: the ball image is in the contact phase of the club (the ball on the club face, not on the line of the free flight; shot record format, section 13.2). The report gives the number of these images in the truth and in the centres.

`centre_check.csv`: the check of vision design section 7.3, for all centres (`all`) and for each set. `zx_mean`, `zx_sd`, `zy_mean`, `zy_sd`, `zr_mean`, `zr_sd`, `error_xy_rms`, `error_r_rms`, `floor_px` (the `centre_sigma_floor_px` that the analysis used), `result`, and `suggested_floor_px` (the new value of `centre_sigma_floor_px` if the check fails: the RMS of the errors of x, y and r).

`calibration.csv` (only with `--calibration-cases`): one row for each synthetic case of task V3-T8. `case`: `fixture_exact_d<d>` (the exact camera calibration), `fixture_charuco_d<d>` (the camera calibration that the ChArUco tool calculated from rendered board pictures of the rig of `flopshot.synth.camcal`, a lens with distortion; the fixture images are rendered with the true lens), `fixture_scale_0.5pct` (a baseline 0.5 % too long), `movement_turn_0.5deg_background` and `movement_turn_0.5deg_plain`. `kind` (`fixture` or `movement`), `camera_calibration`, `passed`. The errors against the truth: `aim_err_deg`, `level_err_deg`, `y_axis_err_deg` (the angles between the columns 1, 3 and 2 of `R_unit_fixture` and the truth), `distance_err_mm`, `position_err_mm` (the reference point, `t_unit_fixture`), `ball_position_err_max_mm` (the largest error of the matched fixture balls in the unit frame), `scale_err_pct` (for `fixture_scale_0.5pct` the scale found, with its sign). The uncertainties that the fixture solver reported: `aim_sigma_deg`, `level_sigma_deg`, `distance_sigma_mm`, `scale_sigma_pct`. `movement_got`, `movement_expected`, `detail`. A fixture row passes when the status is not `fail`, the angles are below 0.2 degrees, the distance and the positions below 5 mm and the scale below 0.3 %.

`report.html`: the same results as tables, and the versions of the analysis, the settings, the detector and the generator, and the seed of each session. It opens without a network.

### Benchmark of Vision 4 (flopshot-benchmark-v4)

    uv run flopshot-benchmark-v4 run --work <folder> --data <folder> [--doc <file>]
                                     [--part ci|full] [--profile <names>] [--any-profile]
                                     [--distance 0.5,0.7] [--set <names>] [--count N]
                                     [--jobs N] [--check] [--note <text>]
    uv run flopshot-benchmark-v4 report --data <folder> --doc <file>
    uv run flopshot-benchmark-v4 check --data <folder> [--part ci|full]
    uv run flopshot-benchmark-v4 compare --baseline <folder> --data <folder> [--doc <file.md>]
                                         [--json <file.json>] [--complete]

The benchmark of the ball speed and the two launch angles of task V4-T7 (issue #89). The design, the two parts and the rules of the check are in `../docs/vision-design.md`, section 12.5.2. The committed report of the full run is `../docs/vision-benchmark-vision-4.md`.

`run` makes the sessions of the shot sets of the part (full size, `flopshot.synth.sets`) in the work folder, runs the benchmark on each session (the real analysis, no result files) and writes the data tables into the data folder after each session: `shots.csv` (one row for each shot), `cells.csv` (one row for each set, profile and distance) and `run.json` (the versions, the commit, the seeds, the times, the number of sessions done). A session that the index of the work folder (`sets.json`) has with the same size, count and spec hash is not made again: a stopped run continues. Each session has its own folder `<work>/<size>-<count>-<spec hash>/`, thus a session of another count is not deleted. Only the main process reads and writes the index. `report` makes the Markdown report again from the data tables. `check` is the check of the targets. The last column of `shots.csv` is `analysis_ms` (issue #416): the time of the analysis of the shot in milliseconds, empty when it is not known. The report gives the median and the 95th percentile of each set from it, and `compare` uses it for its time rules. The column before it is `ambiguous_reasons`: the reasons why the flash numbers or the flash spacing of the shot can be wrong, with a space between them: those of the associate step (for example `rival`, `unused-on-path`, `launch-at-flash`), then `spacing` of the fit (issue #415: the flash spacing of a fit of 2 ball positions is ambiguous, and the shot has no ball speed). The report uses it for the table "the flash count is a cause", and the check of the part `full` uses it for its rule 3 (issue #231: `rival` as the only reason of a failed shot in 2 of 100 shots or fewer in each cell at 0.5 m). A `shots.csv` of before this column can still be read: `report` then tells that the reasons are not known, and rule 3 fails for a cell with a failed shot that has the cause `few_ball_images`. Rule 4 of the part `full` (issue #241): the causes `radius_contradiction` and `few_ball_images` together are a cause of a failed shot of the two cameras in 2 of 100 shots or fewer in each cell at 0.7 m.

| Option | Meaning |
| --- | --- |
| `--part` | `ci` (the default): the first 2 shots of each set of full swings (48 shots) and of each scene set (`full-scene`, `club-cover`, `two-images`: 20 shots), the check of each pull request (the time with 4 processes, the sets included: on the cloud computer with 4 processors and no other work, 25 s for the 48 shots and 188 s for all 68 shots; on the GitHub runner with Windows, 152 s for the 68 shots, and 24 s to 45 s before the scene sets; most of the added time is the render of the 4 shots of `full-scene`; more numbers are in `../docs/vision-design.md`, section 12.5.2). `full`: all the shots of the sets of full swings, of the difficult sets (3000 shots for the two profiles and the two distances) and of the scene sets (1000 shots: `full-scene` with the profile `measured`, `club-cover` and `two-images` with `study` and `study-7`). Only rule 0 of the check counts the scene sets; `compare` is their check. |
| `--profile`, `--distance` | The profiles and the distances. Default: the profiles of each set (`study,study-7`; `measured` for `full-scene`) and `0.5,0.7`. `--profile` is a limit: a set runs only with those of its profiles that the option names, and a set with no profile left is not run (the command names it). |
| `--any-profile` | With `--profile`: each set of the run uses the profiles of `--profile`, also a profile that is not a profile of the set. For example `--profile measured,measured-7 --any-profile --set full-irons` (the sets of full swings with the measured unit of the owner). The check of the targets (`--check` and the command `check`) is only for the profiles of the plan: with other profiles its rule 0 fails, because it counts the shots of each set at its profiles. The committed report is the run of the default profiles. |
| `--set`, `--count` | Other sets and another number of shots of each set (for a partial run by hand). |
| `--size` | `full` (the default). `ci` (320 x 200 pixels) is only for the tests of the command: the targets are for the full size. |
| `--jobs` | The number of processes (1). With more than one, each process has one thread and a low priority, see "The processes of a benchmark" below. |
| `--doc` | Also write the Markdown report. |
| `--check` | Do the check of the targets after the run. |
| `--note <text>` | A text for the row "Note" of the report, kept in `run.json` (for example the computer that rendered the sessions). |

An error or Ctrl+C stops `run` at once: no other session starts, and the sessions that run at that time are stopped and lost. The sessions that finished are in the index and in the data tables. The same command continues the run.

Exit status: 0; 1 when a session or the check fails or a file cannot be written or read; 2 for a bad argument; 130 after Ctrl+C.

**The processes of a benchmark** (issue #582). This is also true for `flopshot-benchmark-v8`:

- With `--jobs 2` or more, each process has one thread for BLAS, one for OpenCV and one for the detector, and a priority below the normal one: the run uses all the processors that are free, and the other programs of the computer come first. Before issue #582 each process started its own threads for all the processor cores. If you stop the main process, also by force, its processes end.
- With `--jobs 1`, the analysis runs in the process of the command, with one BLAS thread, the usual threads of OpenCV and of the detector, and the usual priority. Use it to measure the time of one analysis, without other work on the computer.
- **The times with `--jobs 2` or more depend strongly on the other work of the computer**, more than before issue #582, because the processes have a low priority. Example (8 shots, 4 other busy processes on 4 cores): `analysis_ms` was 481 to 1238 ms before, and 4354 to 10801 ms with the low priority. This is not a slower analysis. For times that count, use `--jobs 1`, or a computer that does nothing else during the run, and write the load into the report.
- The number of processes does not change the results. The number of BLAS threads does: 2 of 40 shots got other last digits with more than one BLAS thread (the largest change: 0.0004 degrees of the HLA). The live analysis also uses one BLAS thread. A report of before issue #582 used more, thus a comparison with it can show such a difference.
- **The times.** The committed reports are of before issue #582. On a computer without other work, a time of a shot with `--jobs 4` is now shorter with the same analysis, because the processes do not compete (measured with 4 processes on 4 cores: approximately a third less processor time for a shot). Thus `compare` with such a baseline can miss an analysis that became slower: the absolute rule for the time finds only a time that is above the limit after this gain. With other work on the computer the opposite is possible: `compare` can report an analysis that did not become slower. The relative times (a set against the sets of full swings of the same report) keep their meaning. A new full report as the baseline removes this limit. A time with `--jobs 1` is approximately the same or a little shorter.

To make the committed report again (on the development PC with other work at the same time: the sets approximately 1 hour 50 minutes on 4 processes, the analysis 58 minutes on 4 processes; the sessions need approximately 2 GB):

    uv run flopshot-benchmark-v4 run --part full --work <empty folder> --data ../docs/vision-benchmark-vision-4 --doc ../docs/vision-benchmark-vision-4.md --jobs 4

**`compare`** (issue #416) compares a run with a baseline, shot by shot, and finds a change for the worse that the fixed limits of `check` do not show. It reads only `shots.csv` and `run.json` of the two data folders. The committed report is the baseline:

    uv run flopshot-benchmark-v4 compare --baseline ../docs/vision-benchmark-vision-4 --data <data folder of the run> --complete

- It compares the shots that the two reports have (the same profile, distance, set and record). A shot only in the run is "new", a shot only in the baseline is "not run". A shot with another seed or another true value is "changed" and is not compared. With `--complete` (for a full run), a shot that is not run or changed is a fault, and also a baseline or a run that is not complete (`"complete": false` in `run.json`). Without it, a report that is not complete gives only a warning, and a small part (`--part ci`) can be compared with the full baseline.
- For each set, profile and distance it gives the percentiles of the errors (50, 90, 95 and the largest), the changes of status, the lost and the gained shots, and the median time of the analysis of one shot. The time is also given relative to the sets of full swings of the same report, thus two computers can be compared. On the same computer, a larger relative time is a regression only if the set itself is also slower.
- The errors of the results from one camera and the uncertainties are not compared: only the status and the count of the results from the two cameras show a change there.
- A shot of the two cameras from inside the three limits to outside or without a value is a regression (the rule "outside"). The finding gives the two counts apart: the shots with an error outside a limit, and the other shots, where a value is not there any more, with the names of these values. The JSON output has them as the lists of records `outside_limit` and `value_lost`, and `value_lost_keys`.
- The rules and their limits are the constants at the top of `flopshot/benchmark/vision4_compare.py`. The output tells each limit.
- A report of before issue #416 has no time for each shot: the time is then "not known", which is not a fault. This is also true for a `run.json` that does not tell if the run is complete.
- `--doc` writes the comparison as Markdown, `--json` as JSON.
- Exit status: 0 no regression; 1 a regression, or a file that cannot be read or written; 2 a bad argument.

A regression that comes with a wanted change of the analysis is not always a fault: read the findings, and put a new full report in the repository with the change. That report is then the baseline. Make it on Linux x86_64, as the scheduled run: the render is not the same on Windows in each pixel.

The workflow `.github/workflows/vision-benchmark.yml` does the full run on GitHub (Linux) on Tuesday and Friday on `main`, and compares it with the committed report. The comparison is in the summary of the run and in the artifact `vision-4-benchmark-full-run`. The run fails for a regression; the check of the targets is only information there. It keeps the sessions in the cache of GitHub: they are made again after a change of a source or data file of `src/flopshot` outside the folders `analysis` and `benchmark`, of `analysis/types.py` or `analysis/detect/regions.py` (their code or constants are used when a session is written), of `uv.lock`, or of the versions of Python, NumPy or OpenCV. A run that a person starts by hand also pushes the report to a new branch `benchmark/vision-4-<run number>` and fails if the check of the targets fails. A person opens the pull request.

### Benchmark of Vision 8 (flopshot-benchmark-v8)

    uv run flopshot-benchmark-v8 run --work <folder> --data <folder> [--doc <file>]
                                     [--part ci|full|profiles] [--profile <names>]
                                     [--distance 0.5,0.7] [--set <names>] [--count N]
                                     [--jobs N] [--check] [--load <text>] [--note <text>]
    uv run flopshot-benchmark-v8 report --data <folder> --doc <file>
    uv run flopshot-benchmark-v8 check --data <folder> [--part ci|full|profiles]

The benchmark of the measured spin of a marked ball (task V8-T4, issue #105). The sets are the spin sets `spin-placed` (the targets) and `spin-nominal` (reported) of `flopshot.synth.sets.plan` (`SPIN_SETS`; `../docs/vision-plan.md`, section 4.8.1). The rule of the shots that count and the rules of the check are in the module text of `flopshot.benchmark.vision8` and in section 2 of the committed report `../docs/vision-benchmark-vision-8.md`.

`run` makes the sessions in the work folder (full size; the index of the work folder as for `flopshot-benchmark-v4`: a session with the same size, count and spec hash is not made again), analyses each record (the time of each shot; the warm-up of the spin step makes the mark fields of the pattern and the grid of the search before the first shot), analyses each record again with the ball label `normal` (the time of a plain ball on the same images, directly before or after the marked shot: issue #306; the order changes for each record in turn, even index of the record in its session: the marked shot first, odd index: the plain shot first, thus a cache that the first analysis makes warm helps the two times equally; the result of the shot is always that of the marked analysis), analyses the first record of the process one time as a plain ball before its first marked shot (not timed: the first-call costs of the steps of a plain ball), analyses the first shot of the process again at the end of its session (the cost of the first shot of the spin step), compares the spin and the orientation of each image with `truth.json` (the orientation with the truth of the flash number given and with the truth of the flash that the image really shows), and writes `shots.csv`, `images.csv`, `cells.csv` and `run.json` after each session. `report` makes `cells.csv` and the report again; it does not change the other data tables. `check` is the check of the targets. A file `notes.md` in the data folder is a text of a person: the report gives it as its last section ("9. Notes"), and `run` does not change it.

| Option | Meaning |
| --- | --- |
| `--part` | `ci` (the default): the first 6 shots of `spin-placed` at each distance (12 shots). The CI job "Light" runs it for each pull request. Each record is now analysed as a marked ball and as a plain ball (issue #306): the time of the part `ci` on GitHub is measured after this change (the job "Light" of the pull request); the earlier value (61 s on 2 processes on the development PC, the render included) was before this change. `full`: the 52 shots of each spin set at each distance (208 shots; the render approximately 13 minutes on 4 processes, the analysis approximately 10 minutes on 1 process: each record is analysed as a marked ball and as a plain ball). `profiles`: the shots of `full` with each profile of `ALL_PROFILES` (`measured`, `measured-7`, `study`, `study-7`, `default`; 1040 shots; issue #310). The rules 1 to 4 apply to the profile `measured` only; section 8 of the report gives the result of each other profile (reported, not a rule). |
| `--profile`, `--distance` | Default: the profiles of the part (`measured` for `ci` and `full`) and `0.5,0.7`. |
| `--set`, `--count` | Other spin sets and another number of shots (for a partial run by hand). |
| `--jobs` | The number of processes (1). A time of a shot with more than one process is longer than on a computer that does only this analysis, and much longer if other programs calculate at the same time. With more than one, each process has one thread and a low priority, see "The processes of a benchmark" in the section of `flopshot-benchmark-v4`. |
| `--load` | A text for the row "Load" of the report: the other work of the computer during the run. |
| `--note` | A text for the row "Note" of the report. |

An error or Ctrl+C stops `run` at once: no other session starts, and the sessions that run at that time are stopped and lost. The sessions that finished are in the index and in the data tables. The same command continues the run.

Exit status: 0; 1 when a session or the check fails or a file cannot be written or read; 2 for a bad argument; 130 after Ctrl+C.

To make the committed report again (the second command uses the sessions of the first one and measures the time of each shot on 1 process; do not run other work at the same time). The texts of `--load` and `--note` are the texts of the committed `run.json`; change them when the conditions of your run are different:

    uv run flopshot-benchmark-v8 run --part profiles --work <empty folder> --data <other folder> --jobs 4
    uv run flopshot-benchmark-v8 run --part profiles --work <the same folder> --data ../docs/vision-benchmark-vision-8 --doc ../docs/vision-benchmark-vision-8.md --jobs 1 --check --load "no other work during the analysis (1 process); the sessions and the render time are of an earlier run of the same command with --jobs 4" --note "Development PC (Windows, 8 threads). The sessions were rendered by an earlier run of the same command with --jobs 4 and reused (the same spec hashes)."

Section 4 of the report gives the share of the status `measured` (of the shots with a measured spin, the shots whose spin rate and spin axis both have the status `measured`) for each profile, set and distance, with the flags of the other measured spins (issue #307). Section 7 gives the candidates of the number of turns for each profile and the shots where the spin model selected another candidate than the best fit.

Section 5 of the report gives the orientation error of one image. Rule 4 of the check uses the error against the true flash of the image (issue #305, owner decision of 25 December 2026; the limits did not change): the flash whose true circle is nearest to the circle of the detector. An image has no true flash when the nearest circle is more than 0.25 radii away, when the second nearest one is less than 0.5 radii away, or when the ball at rest is as near or nearer: its error is then against the flash number given. An image with an orientation, without a true flash and with a flash number that the truth does not have has no error: rule 4 does not use it. The lines of rule 4 and section 5 give the numbers of these images. Section 5 also gives the largest error against the flash number of the associate step, and the shots with shifted flash numbers (reported, not a rule; issue #494). The columns of `images.csv`: `flash` and `error_deg` (the flash number given and the error against it), `flash_true` (-1: it cannot be found), `centre_px` (the distance of the two centres), `error_true_deg` (the error against the true flash) and `oriented` (the image gives an orientation). The columns of `shots.csv`: `images_true_flash`, `images_shifted` and `flash_shift` (for example `-1:8`: 8 images with the number of the flash before the true one). Data tables of an earlier version do not have the columns of the true flash: rule 4 and section 5 then use the flash number given, and the report tells it. Mixed data tables (only a part of the rows has a true flash) use the flash number given for all the rows, and the report and the check tell it.

Section 6 of the report gives the time of a marked shot (median, 90 %, largest, number above 2 s) and of the same records as a plain ball, the ratio of the two medians and the difference of the two times of one shot, for each set and distance. The time is reported only: it is not a rule of `check` (owner decision of 18 December 2026, issue #306). It depends on the computer and on its load: run the command with `--jobs 1` and without other work.

The row "Time" of section 1 gives the render time of the sessions that the run did not make from the index of the work folder: it is the time of the run that made them (the first command), not of this run.

### Analysis of a recorded session (flopshot-analyse)

    uv run flopshot-analyse <session folder> [--records 3-10] [--detector classic]
                            [--calibration auto|real|synthetic|none] [--force] [--utc <time>] [--debug]

The replay tool (task V4-T6, issue #88). The command does the analysis on each shot record of a recorded session, without the app, and adds an analysis result file to each record: `analysis.json` if the record has no result, else `analysis_<n>.json` (shot record format, section 12). The result has the origin `replay`. The design is in `../docs/vision-design.md`, section 12.4. `python -m flopshot.analysis.cli` is the same command.

| Option | Meaning |
| --- | --- |
| `<session folder>` | One session folder. The command ignores the `.partial` folders. A missed-shot record gets no result. |
| `--records` | Only these record numbers, for example `3-10` or `1,4,7-9`. Default: all. |
| `--detector` | The detector of the ball images. Only `classic` (the first detector) at this time. |
| `--calibration` | `auto` (default): `synthetic` for a session with the synthetic mark (also when its `session.json` names a camera calibration), else `real` when the session names a camera calibration or has session calibrations, else `none`. `real`: the camera calibration of the calibration store and the session calibrations of the session ([camera calibration](../docs/calibration.md), section 10.1). `synthetic`: the values of a perfect calibration from the rig and the geometry of `truth.json` of the synthetic session (never the shot data); the result has `calibration_id` and `session_calibration_id` `"synthetic"`. Only for a synthetic session. `none`: no camera calibration and no session calibration; the result has `calibration_id` `null`, no ball values and no club speed ([vision design](../docs/vision-design.md), section 11.4). OpenGolfSim never gets such a result. |
| `--force` | Add a result also to a record that has a result of the same versions, or a result with versions that cannot be compared. `--force` never adds a file when a result of a newer analysis, or a file of a later `format_version`, is there (section 12.2: an older analysis writes outside the record folder); the line of the record tells why. |
| `--utc` | The time for `created_utc` of the result files (ISO 8601). Default: the time of the computer when each result is complete. |
| `--debug` | Show the debug messages and the traceback of each error. Without it, each error is one line: the type and the text of the error. |

Rules:

- **The session lock.** The command takes the session lock (`session.lock`) before it reads the session and keeps it to the end. If an app has the session open, the command writes nothing and stops with the exit status 3. It does not wait.
- **The raw files do not change.** The command adds only the result files, and the lock file `session.lock` when the session has none (as the app does). It does not change or delete a file. It writes each result to a temporary file in the record folder, then gives the final name with an operation that does not replace a file (`flopshot.storage.results`). It checks each result against the fields of section 12 of the shot record format before the write.
- **A newer analysis.** A record that has a result gets a new file only if this analysis is newer than each result of the record: the command compares `analysis_version`, then `settings_version`, then `detector_version`, as version numbers. With the same versions, the record is not analysed again. If a result of a newer analysis is there, the command writes no file into the record folder (section 12.2). The origin of a result does not count. `--force` adds a file over a result of the same versions or of versions that cannot be compared, but not over a result of a newer analysis or a file of a later `format_version`. The earlier files stay.
- **Errors.** If the analysis of a record stops with an error, or the record cannot be read, the record gets a result with `result` `"failed"` and the reason in `error`. The command then continues with the next record. Another error in the work on one record (for example a record folder that cannot be listed, or a write that fails) gives no file; the command also continues. Each error is one line (the type and the text of the error); `--debug` shows the traceback. Ctrl-C stops the command: it releases the session lock, writes one line and exits with the status 130. The results written before stay.
- The command writes a line for each record (the file, `result`, the status of each value and the quality flags) and a summary with the time. The records are analysed one after the other, in one thread. The [capture app design](../docs/capture-app-design.md), section 7.1, gives the measured time for a real record.

Exit status: 0 when each selected shot record has a result (new or already there), 1 when a record had an error (an exception, a record that cannot be read, a write that failed), 2 for a bad argument, 3 when the session cannot be used (not a session folder, in use by an app, cannot be read), 130 after Ctrl-C.

### Evaluate many shots (flopshot-evaluate)

    uv run flopshot-evaluate <folder>... [--records 3-10] [--function <file.py>:<name>] [--out <file>]
                             [--jobs N] [--calibration auto|real|synthetic|none]
                             [--no-stored-detections] [--normal-priority]

The command does the analysis on many shot records in more than one process (issue #582). It is for a comparison of two versions of the analysis, or of a variant that you try. It uses the computer better than a script of your own: each process has one thread, the priority is low (all the free processors, but other programs come first: the evaluation is slow while they calculate), and the detections of an earlier evaluation are used again. A folder is a session or a folder with sessions at any depth. Missed shots and `.partial` folders are not used.

| Option | Meaning |
| --- | --- |
| `--records` | Only these record numbers of each session, for example `3-10` or `1,4,7-9` (all). |
| `--function` | A function of your own in place of the usual analysis: `<file.py>:<name>` or `<module>:<name>`. |
| `--out` | The file for the results. Without it, the results go to the standard output and the summary to the standard error output. The file cannot be in one of the sessions. The command examines it before the first record: a file that cannot be written stops it at once. |
| `--jobs` | The number of worker processes (all the processors that the command can use, 61 at most on Windows; not more than the number of records). |
| `--calibration` | As for `flopshot-analyse` (`auto`). |
| `--no-stored-detections` | Detect the balls and the club in each frame again, and store nothing. |
| `--normal-priority` | The workers get the usual priority. |

The result is one line of JSON for each record: `session`, `record`, `folder`, `error` (`null`, or the text of the error) and `value`. The usual value has the fields of `analysis.json` that come from the analysis (shot record format, section 12.3). The lines have the sequence of the folders, the sessions and the record numbers, for each number of workers, and they contain no time: two files of the same code are equal. The lines are UTF-8 on each system, in the file and on the standard output. The summary gives the shots for each second and the processor time for a shot.

A function gets the input of the record and the detector, and gives plain data (numbers, texts, lists, dictionaries):

    # variant.py
    from flopshot.analysis import analyse_record

    def speed(inp, detector):
        return analyse_record(inp, detector).quality.values["ball_speed_mps"].value

    uv run flopshot-evaluate <folder> --function variant.py:speed --out speed.jsonl

In a Python script, use `evaluate(find_records([folder]), speed)` of `flopshot.evaluate`. The script needs the block `if __name__ == "__main__":`, because a worker process imports it again.

- The standard output of your function (`print`, compiled code, a program that it starts) goes to the standard error output: only the results are on the standard output. In a script with `evaluate`, this is not so for the code of the script outside the `__main__` block, which each worker process also runs.
- An error in one record is a result with the text of the error, also when the worker process ends (for example a fault in compiled code) or when JSON cannot show the value. The other records continue. The command prints the traceback of the first error.
- Ctrl+C stops the workers at once. After Ctrl+C, and after an error that stops the evaluation, the results of the complete records go to `<out>.partial` (without `--out`: to the standard output); `<out>` does not change.
- A worker process that ends at its start is started again. After 3 such ends one after the other the evaluation stops. In Python, `EvaluationError.finished` then has the results of the complete records.
- If a file cannot be written at the end, the results go to a new name near it (`<out>.1`, `<out>.2` ...), and if this is not possible, to the standard output. The command tells the place, and the exit status is 3.
- The command writes nothing into the sessions, takes no session lock and sends nothing. It reads `truth.json` only for the synthetic calibration (the rig and the geometry), as `flopshot-analyse`.
- The results are those of the live analysis (one BLAS thread). `flopshot-analyse` and `flopshot-benchmark` use more BLAS threads: a few results have other last digits there.
- For the check of the targets use the benchmarks, not this command: it does not compare with the truth. Two evaluations at the same time divide the computer.

Exit status: 0; 1 when a record had an error; 2 for a bad argument; 3 when the evaluation is not possible (no session, no record, a function that cannot be loaded, or a file that cannot be written); 130 after Ctrl+C.

### The time of each step of the analysis

    uv run python tools/analysis_times.py <session folder>... [--records 1,4-8] [--calibrations <folder>] [--repeat 1]

The script analyses the recorded shots one after the other in the two worker processes of the live analysis, and prints the seconds of each step for each shot, then the median, the largest time and the share of each step (issue #418). `detect` is the time that the shot waits for the detector after the flight fit, because the two run at the same time. The script only reads the sessions. Close the other programs first. The [capture app design](../docs/capture-app-design.md), section 7.1, has the measured times.

### Compare the balls of two versions of the detector

    uv run python tools/compare_detector.py <folder>... [--old <revision>] [--calibration auto|real|synthetic|none]

The script answers one question: does a changed detector, for example a faster one, still find the same balls in your recorded shots (issue #587)? It takes the code of the old revision from git into a temporary folder (without `--old`: the commit of `main` that the branch comes from), analyses each shot with the old and with the new code, and prints one line for each shot: the ball images, the lost and the new ones, the largest change of a centre and of a radius, the ball speed, HLA and VLA, and the time of the detect step. The last line is one of these:

- `SAME BALLS` (exit status 0).
- `DIFFERENT`, with the list of the differences before it (exit status 1).
- `NO RESULT`, with the reason (exit status 2): a frame cannot be read (the list is before it), or no frame of a stream window was compared, or the two versions found no ball image in these frames. Only shots from stream mode use the finder for dim ball images. Other shots in the same folder are permitted.

An error also has the exit status 2. If the old code is the same as the code in the folder, the script stops: on `main` after a merge, give the revision before the change with `--old` (for example `--old HEAD~1`). A revision from before the compiled kernels (issue #572) is not possible. The text at the start of the script gives the limits. A ball image that is mostly hidden can move by some pixels because of a change in the last digit of a number; the line of the difference then shows a large uncertainty.

It writes nothing into the sessions. It compares the times only if the two versions used their compiled kernels. For the old code, build them one time in a second checkout of the old revision: the output gives the commands. Real shots are the important ones: the synthetic frames of the tests do not have the light and the compression of a real camera.

### The ball images that the detector finds in real shots

    uv run python tools/real_ball_images.py <session folder>... [--jobs 4] [--calibrations <folder>] [--list] [--rest] [--json <file>]

The script counts, for the stored shots of stream mode, the ball images that are in the picture, those that are visible and those that the detector finds, for each session and camera (issue #694). For a visible image that the detector does not find, it names the step that loses it. The places of the ball come from the fitted flight path, which does not use the detector, and from a search in the difference of the lit frames; they are an estimate, not a truth. The text at the start of the script gives the limits: the type `search` also has glints and shoes. `--rest` compares the spread of the ball at rest between the frames of a shot with the stated uncertainty, for all the images and for the images with a radius uncertainty of 1.3 px or more and below it. It only reads the sessions and prints only numbers.

### False ball images of round objects

    uv run python tools/false_ball_objects.py [--count 100] [--seed 99] [--flashes 2] [--jobs 4]

The script makes synthetic pictures of objects that are round but not a ball (an ellipsoid, a shoe with a strap, a box, a leg, cylinders, a soft spot). It prints how many of them give a ball image, with and without the second search of the detector (issue #694). Use it before and after a change of a limit. The rates are not those of a real room.

### Stored detections

The detect step (the balls and the club in each frame) uses the largest part of the processor time of an analysis. An evaluation of a later step (club, spin) needs the same detections again each time. `StoredDetector` (`flopshot.analysis.detectstore`, issue #582) keeps them on the disk. Only the evaluation tool uses it. The live analysis, `flopshot-analyse` and the official benchmarks always calculate.

- **When a stored detection is used.** Only if all of these are the same: the image, all the values that the detector gets with it, the source files of the detector (`analysis/detect` and each module of the app that it imports, also edits that are not committed), the constants and the functions in the memory of the process (their instructions and their default values), the versions of Python, NumPy and OpenCV, the system and the processor, the number of threads of BLAS and of OpenCV, and the compiled kernels (the hashes in the loaded library). Else the detector calculates. A change of `associate.py`, `fit.py`, `settings.py` or another later step keeps the stored detections.
- **Files that make all the detections again.** Each change of the text of a file in `analysis/detect`, and also of `analysis/types.py`, `analysis/calibration.py`, `analysis/geometry.py`, `analysis/levenberg.py`, `native.py`, `native_sources.py` or `native_store.py`: the detector imports them. A comment counts too. `detector_modules()` gives the list.
- **What it does not see.** A script that replaces a function of NumPy or OpenCV itself (`cv2.GaussianBlur = ...`). After the first detection of a process, it also does not see a script that changes a value inside an object that stays: a field of a constant dataclass of the detector (`object.__setattr__(...)`), or a list in a tuple. It sees a new object in the place of the constant. Stop the store for such a run (`--no-stored-detections`).
- **The results** have the same bits as without the store. The times of an analysis are shorter: do not use the store to measure times.
- **Where it is.** `%LOCALAPPDATA%\FlopShot\detections` (Linux: `~/.cache/flopshot/detections`). It is not in the data folder of the shots. The environment variable `FLOPSHOT_DETECTIONS` gives a different folder, or stops the store with the value `off`. A program that gives a folder to `StoredDetector` uses that folder also with `off`.
- **The size.** One frame uses approximately 1 kB (one block of the disk, 4 kB). Above 200 MB the detections of old states of the code are removed first, then the oldest files. You can remove the folder at any time.
- **Faults.** A damaged file is calculated and written again. If the folder cannot be written, the evaluation continues without the store, and the log has one line. If the store does not know a value in the code of the detector, or if this code imports a package other than the Python library, NumPy and OpenCV (also in a function), it also stops with one line in the log (`no stored detections: ...`).
- **Commands** (in `software/host`):

      uv run python -m flopshot.analysis.detectstore info       the folder, the number of files, the size
      uv run python -m flopshot.analysis.detectstore clear      removes the stored detections

- **The effect** (December 2026, Linux, 4 processor cores with other work on them, 40 synthetic records with 80 frames, one process, one BLAS thread): processor time 29 s to 32 s without the store (frames one after the other), 28 s to 30 s in the first run, 7 s to 11 s in the second run (two measurements).

### Comparison report (flopshot-compare)

    uv run flopshot-compare <session folder>... [--out <report folder>] [--mic-distance-m M] [--utc <time>]

The comparison of the images and the radar (task V6-T4, issue #97). For each shot record, the command compares the club speed and the ball speed from the images with the speeds from the radar, and the impact time from the images with the microphone time and the radar detection. The design is in `../docs/vision-design.md`, section 12.7. `python -m flopshot.dataset.comparison` is the same command.

The command only reads files: `session.json`, `shot.json` of each shot record, and the best analysis result of each shot record (shot record format, section 12.2: the highest `analysis_version`, then the highest `run`). It calls no analysis step and reads no `truth.json`: thus give each session to `flopshot-analyse` first. (The module does not import the analysis package itself, but the process loads it through `core.checks`.) It ignores the `.partial` folders and the missed-shot records. It does not take the session lock and writes nothing into a session folder.

| Option | Meaning |
| --- | --- |
| `<session folder>...` | One or more session folders. Two different folders with the same name are refused. |
| `--out` | The report folder. Default: `comparison` in the current folder. A folder in a session folder is refused (exit status 2): the files of a session do not change. |
| `--mic-distance-m` | The distance from the ball to the microphone, in metres (0 or more), for all the records. Without it: the distance of the session calibration that applies to each record (status `ok` or `warning`), and for a record without one the default 1.0 (the app constant `MIC_DISTANCE_M`, not a measured distance). The sound delay is this distance divided by 343 m/s. |
| `--utc` | A fixed time for the report (ISO 8601, for example `2026-12-21T10:00:00Z`). Two runs on the same files then give the same bytes. Without it, the HTML file has the time of the computer. |

Exit status: 0 when each shot record has an analysis result that can be read, 1 when the files are written but a shot record has no result that can be read (or when the files cannot be written), 2 for a bad argument, 3 when a session folder cannot be read (then no file is written).

Files in the report folder (the CSV files are UTF-8 with a byte order mark, as the statistics CSV; a header line, the separator `,`; an empty cell is a value that is not known; a number has 6 significant digits, except a controller time, which has its full value):

`comparison_shots.csv`: one row for each shot record, sorted by the session folder name, then the record number.

| Column | Meaning |
| --- | --- |
| `session`, `record` | The session folder name and the record number |
| `analysis_file`, `analysis_version`, `result` | The best analysis result. Empty if the record has none that can be read. |
| `club_speed_mps`, `club_speed_sigma_mps`, `club_speed_status`, `club_speed_method` | The club speed of the images: the value, the uncertainty, the status, the method. From `club_speed_sources.images` of the result if it has that object, else from `shot.club_speed_mps`. The status is that of `shot.club_speed_mps`. |
| `radar_club_speed_mps`, `radar_club_speed_status` | `radar.club_speed_mps` |
| `radar_club_difference` | `comparison.radar_club_difference`: (images - radar) / radar |
| `ball_speed_mps`, `ball_speed_status`, `radar_ball_speed_mps`, `radar_ball_speed_status`, `radar_ball_difference` | The same for the ball speed |
| `launch_us`, `impact_us` | `times.launch_us` and `times.impact_us` of the result (controller us) |
| `mic_us`, `radar_us` | The microphone time and the radar detection of the controller record (`shot.json`) |
| `mic_distance_m`, `mic_distance_source`, `sound_delay_us` | The distance to the microphone, its source (`given`: `--mic-distance-m`, `session_calibration`, or `default`: not measured) and the sound delay |
| `mic_impact_us` | `mic_us` - `sound_delay_us` |
| `mic_difference_us` | `times.mic_difference_us` of the result. If it is null: `impact_us` - `mic_impact_us`. When the value of the result is used, the note tells it: the analysis used its own sound delay. |
| `radar_lead_us` | `impact_us` - `radar_us`. Positive: the radar detection is before the impact. `radar_us` is the end of the last radar block of the detection (steps of about 5 ms): this is the lead of the trigger before the impact, not a second impact time. The analysis result has no field for an impact time from the radar. |
| `first_flash_us` | The smallest flash start of the frames of `shot.json` |
| `note` | Why values are missing, for example `no analysis result`, `later format: ...`, `<file> cannot be read (<error type>)` (no path), `radar none`, `club speed none: <the notes of the cameras>`, and `mic_difference_us from the analysis file, not calculated by the report` |

`comparison_summary.csv`: one row for each session and quantity, then the rows of all sessions (`session` = `all`). The columns `shots` (the shot records), `with_result` (the shot records with a result), `quantity` (`radar_club_difference`, `radar_ball_difference`, `mic_difference_us` or `radar_lead_us`), `n` (the values in the statistics), `n_estimated` (for `radar_club_difference` and `radar_ball_difference`: the rows whose value from the images has the status `estimated`; they are not in the statistics, which use only `measured` image values, as the benchmark; 0 for the times), `mean`, `sd` (the sample standard deviation, empty for fewer than 2 values), `median`, `p95_abs` (the 95th percentile of the absolute values), `min`, `max`.

`comparison.html`: one page without a script or a link to another file: the summary table, a chart of the speed from the images against the speed from the radar (club and ball, with the line of equal values), a chart of `mic_difference_us`, and the table of the shot records. When a quantity has no value, the page tells it ("no value"). The synthetic sessions have no radar values at this time: the signal of the simulated radar is a constant tone, which gives no speed.

### Comparison with the reference data (flopshot-compare-reference)

    uv run flopshot-compare-reference <session folder>... [--out <report folder>] [--utc <time>]

The comparison of FlopShot with a second launch monitor (issue #144). First type the values of the device (section "Capture mode and the reference data") and analyse the sessions with `flopshot-analyse`. For each shot, the command compares the ball speed, the launch angles, the club speed and the spin of the best analysis result with the reference data. It gives the mean of the differences (bias) and their spread for each session, for each club, for each session and club, and for all. `python -m flopshot.dataset.reference_comparison` is the same command.

The command only reads the sessions. It writes three files into the report folder: `reference_report.html` (open it in a browser: the limits, the tables and the charts), `reference_summary.csv` and `reference_shots.csv`. The default report folder is `reference-comparison` in the current folder. A folder in a session folder is refused.

- The reference values are not true values, and the sign rules of the device are not confirmed on the device. Read the part "Limits" of the page before you use a number.
- Only a pair of two measured values counts in the statistics.
- A record with the report false trigger or bad capture does not count. The file `reference_summary.csv` gives the number of these records in the column `n_reported`.
- Synthetic sessions are not counted together with real sessions.

Exit status: 0, 1 when the files are written but a shot record with reference values has no analysis result that can be read (or when the files cannot be written), 2 for a bad argument, 3 when a session folder cannot be read. A `labels.json` that cannot be read does not change the status: the output and the page name the record. [The data set export](../docs/dataset-export.md), section 10, gives the rules and the columns of the files.

### Test bench of the radar club detectors (flopshot-radar-bench)

    uv run flopshot-radar-bench generate <set folder> [--seed 1] [--count KIND=NUMBER] [--only]
    uv run flopshot-radar-bench detectors
    uv run flopshot-radar-bench replay <set, .npy file, record folder or session folder> [--out <folder>]
    uv run flopshot-radar-bench report <set> [--detector v0] [--defaults-only] [--group-by <key>] [--out <folder>] [--csv]

The command runs the C code of the club detectors of the firmware on radar data, on the computer (issue #413). `generate` makes a set of synthetic radar data in a new or empty folder; the same seed gives the same set. `detectors` lists the detectors and their parameters. `replay` runs detectors on a set, a file or records. `report` evaluates detectors on a set. The command needs no board, but it needs a C compiler (gcc, cc or clang; on Windows MinGW-w64), because it compiles the C code itself. The specification is [the radar detector bench](../docs/radar-detector-bench.md). The data of a set is a model: a result does not prove that a detector operates on the board.

### Triage report (flopshot-triage)

    uv run flopshot-triage <session folder>... [--output <file>] [--mic-distance-m M] [--no-images | --failed-images-only]
                           [--no-detect] [--max-width <px>] [--title <text>] [--utc <time>]

One HTML page that tells where the records of a session fail (issue #420). For each record: the first failed step (trigger, frames, exposure, ball found, association, fit, calibration, output), the causes, the times, the shot data, and small images with the circles of the detector. For each session: the records by their first failed step, the causes, and pass, fail or not known for each "complete when" line of stages 3, 4 and 5 of the critical path. The rules are in `../docs/triage-report.md`. `python -m flopshot.triage.cli` is the same command.

The command only reads the files of a session. It takes no session lock, writes nothing into a session folder and reads no `truth.json`. It starts no analysis: give each session to `flopshot-analyse` first, else the last four steps are "not known". The app does this for a live shot.

| Option | Meaning |
| --- | --- |
| `<session folder>...` | One or more session folders. Two different folders with the same name are refused. With more than one, the page also has the conditions for the set. |
| `--output` | The HTML file. Default: `triage.html` in the current folder; an earlier file is replaced. A file in a session folder, a folder, and a file that is not a regular file (for example a device) are refused (exit status 2). |
| `--mic-distance-m` | The distance from the ball to the microphone, in metres (0 or more). `--mic-distance` is the same option. Without it: the distance of the session calibration that applies to each record (status `ok` or `warning`). A record without one has the default 1.0 (the app constant `MIC_DISTANCE_M`, not a measured distance), and its time from the detection to the impact is the value of the capture check, which has the distance of the recording. The page tells which distance it uses. |
| `--no-images` | No small images. This is the fastest report. |
| `--failed-images-only` | Small images only for the records in which not all the steps pass. Default: each shot record gets its images. |
| `--no-detect` | Do not start the detector: the images show only the ball at rest of the analysis result. |
| `--max-width` | The largest width of a small image, in pixels. Default: 320. |
| `--title` | The title of the page. |
| `--utc` | A fixed time for the report (ISO 8601). Two runs on the same files then give the same bytes. |

The detector uses most of the time: 41 s for 24 records of full size (approximately 1.7 s for each record), and less than 1 s for the same session with `--no-detect` or `--no-images` (measured on Linux, 4 processor cores, December 2026). The progress goes to the error output. A short summary goes to the standard output: the records by their first failed step, and the conditions by their state.

Exit status: 0 when the report is written (also when records fail or have no analysis result: the report shows it; and when the summary cannot be written to the standard output: the error output tells it), 1 when it cannot be written, 2 for a bad argument, 3 when a session folder cannot be read (then no file is written), 130 after Ctrl-C.

### Play a synthetic session

The simulated controller can play the records of a synthetic session to the app as live shots (task V2-T7, issue #131). The app then records a new session. Use it to test the app and, later, the analysis with known shots (vision plan, section 4.8).

    uv run flopshot-record --sim --play <session folder> [--every S | --speed F]
    uv run flopshot --sim --play <session folder> [--every S | --speed F]

**`--play` operates only with `--sim`.** The tools refuse `--play` with `--port` or `--tcp`: a session is never played to a real controller.

What occurs:

1. The tool reads the session. It plays only a synthetic session (with the synthetic mark of `session.json`). It plays the shot records and ignores the missed-shot records.
2. The shots come only while the simulated controller is armed, as in each `--sim` session. `flopshot-record` arms the simulated controller itself (no arm command). In the app, push R.
3. For each record, the simulated controller sends the controller lines of the record (`link.txt`). Each controller time moves into the clock of the simulated controller by the same value (`offset_us`, a multiple of 5000 us). Thus the flash times relative to the trigger are equal to the source. At the camera trigger of the shot, the test cameras give the stored images of the record: the new images have the same pixels.
4. The time between two shots is the time of the source session. `--speed F` divides it by F. `--every S` gives S seconds. A shot that is due waits until the simulated controller can start it (armed, and with the tee watcher, the ball gate open).
5. Watch frames: the session does not keep them. The tool makes them again from `truth.json`: the ball of the next record on the tee before each shot, and no ball after the shot. Thus the tee watcher of the app sees the ball and opens the ball gate.
6. After the last record, the player stops. `flopshot-record` tells it and ends the session when the last record is written. The app shows the message "The played session has no more records" in the window: end the session. The player does not start again at the first record.
7. A `stop`, a `disarm`, a fault or the end of the arm time during a played shot (for example Esc in the app) changes the shot as the firmware does (issue #167). If it comes before the first flash, no flash fires: the record has no flash times, the test cameras give a dark frame, and the record has no `truth.json`. If it comes after the start of the first flash, all the flashes fire: the firmware cannot stop a flash sequence. A `stop` during the data collection of the controller ends the controller record (`aborted`): the radar samples that did not arrive are `missing`. A later `stop`, a `disarm`, a fault and the end of the arm time do not end the record. After a new arm, the player plays the next record. It does not play the stopped record again.

   Known limit: a played session with a shot that was stopped before its first flash cannot be played again. That record has no `truth.json`, so the player refuses the session.

The new session has the synthetic mark of the source session, with the object `played` (shot record format, section 6.1). Thus it does not mix with real sessions in the statistics. Each new record has `truth.json`: the truth of the source record with the times moved by `offset_us` (shot record format, section 13.5). Thus the benchmark operates on a played session.

**OpenGolfSim**: the shots of a played session do not go to OpenGolfSim without your permission, because OpenGolfSim plays each shot as a real shot. `flopshot-record --opengolfsim` sends them only with `--opengolfsim-send-played`. The app `flopshot` asks you one time for each session when the OpenGolfSim output is on (section 13 of [OpenGolfSim shot output](../docs/opengolfsim-output.md)).

The session calibration does not operate with `--sim` or `--play`: it needs the cameras in stream mode, and the test cameras of these options are in trigger mode. The tests of the live calibration (`tests/live_calibration_rig.py`) give the frames to the session calibration of the app core themselves.

## Make the example session again

    uv run --with pillow python ../docs/examples/shot-record/make_example.py

The option `--with pillow` installs `pillow` only for this command: it is not a dependency of the app or of the tests.

## Record a session without windows (flopshot-record)

The tool `flopshot-record` records a session without the user interface. It starts a session in the data root, receives the shots, matches the camera frames, does the checks and writes the records. It shows one line for each event: the record number, the verdict, the checks that failed, the progress of a missed-shot transfer, the warnings and the errors.

**`flopshot-record` does not arm the strobe.** It never sends `ready` or `bench`. It sends `stop` at the end of the session. To record real shots with the strobe, use the app `flopshot` (section "Run the app").

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU OPERATE THE STROBE.**

### Run it with the simulated controller

The option `--sim` starts the simulated controller and two test cameras in the same program. The test cameras give synthetic images. The tool sends `trig` to the simulated controller each 15 s, so that records appear.

1. Open a terminal in the folder `software\host`.
2. Do the command:

        uv run flopshot-record --sim --every 5 --club 7i --ball normal --player Jordan

3. Push the keys of the table below. Push `q` to end the session.

### Run it with the controller board

1. Connect the controller and the two cameras to the computer.
2. Close all other programs that use the port or the cameras.
3. Do the command (use your port name):

        uv run flopshot-record --port COM5 --club 7i --ball normal --player Jordan

The tool uses the cameras with 1280 x 800 pixels. In stream mode it uses the Media Foundation reader: MJPG with 120 frames each second (the 0C45:636D cameras give a frame each 8.29 ms), and a record keeps the JPEG data of the camera without change. If the compiled reader is not there, or with `--camera-backend dshow`, it uses DirectShow: it asks for MJPG with 60 fps, DirectShow converts each frame to BGR, and the camera layer makes 8-bit grey from it and records this in `pixels` of the camera settings. With `--camera-mode trigger` it always uses DirectShow and asks for YUY2 with 10 fps (issue #532).

Camera options of `flopshot-record`:

| Option | Function |
| --- | --- |
| `--rotation-a 180`, `--rotation-b 180` | Turn the frames of camera A or B by 180 degrees (for a camera that is mounted upside down). Default: the rotation that the capture app stored on this computer (page `Settings`, section "Cameras"), else 0. The tool prints the rotation of each camera at the start. The records keep the turned frames and the value `rotation`. |
| `--camera-backend auto`, `mf` or `dshow` | How the app reads the cameras in stream mode. `auto`: the Media Foundation reader of the app, or DirectShow if its compiled library is not there (a message tells it). `mf`: only the reader; without the library the session does not start. `dshow`: only DirectShow. The trigger mode always uses DirectShow. Default: the value `cameras/backend` that is stored on this computer, else `auto`. There is no field for it on the page `Settings`. |
| `--camera-stream-focus auto` or `manual` | The flag of "Focus" that gives the stream mode, only for a camera of a model that the app does not know (see "Camera models"). For a camera of a known model the table applies: another value is refused and the camera does not open. |

Without `--camera-a` and `--camera-b`, camera A is the first FlopShot camera (a camera of the table of the camera models, by its USB VID:PID, or with the USB name U20CAM-9281M) and camera B is the second. If the tool finds no FlopShot camera, it uses the first and the second USB camera. The tool tells you when it selected a camera by the order. To select a camera, give its USB serial number or a device path from `uv run flopshot-camera-probe --list`.

The tool keeps the serial port open during the session. Another program cannot use the port at the same time.

With `--tcp`, the tool also opens the real cameras. Add `--no-cameras` if you do not want this.

### Keys

| Key | Function |
| --- | --- |
| `m` | Missed shot: the controller sends the last 10 s of radar data. Wait until the tool shows the result. |
| `f` | False trigger (toggle) on the last record |
| `b` | Bad capture (toggle) on the last record |
| `u` | Undo the last label change of the last record |
| `q` | End the session and stop the tool |

On Windows in a console window, each key operates immediately. In other terminals, push Enter after the key.

Do not select text in the console window while the tool records. In a Windows console with QuickEdit mode, a selection stops the output of the tool until you push Enter or Esc. The capture continues during this time, but the lines appear later. To disable QuickEdit mode, click the icon of the window, select Properties, and clear "QuickEdit Mode".

To end the session, push `q` or Ctrl+C. Then wait until the tool shows the counts: it writes the open records and ends the session. Ctrl+C does not stop this step. If the session did not start or its end had an error, the exit code of the tool is 1.

### Options

| Option | Function |
| --- | --- |
| `--sim` | The simulated controller and two test cameras |
| `--port COM5` | The serial port of the controller |
| `--tcp 127.0.0.1:7878` | A simulated controller (`flopshot-sim`) in a different terminal. The text is `HOST:PORT`: the host is mandatory, the port is from 1 to 65535, an IPv6 address is in brackets (`[::1]:7878`). Each command reads `HOST:PORT` with this rule. |
| `--every 15` | With `--sim`: the time in seconds between two `trig` commands. With `--play`: the time in seconds between two shots. |
| `--seed 1` | With `--sim`: the random seed of the simulated controller |
| `--play FOLDER` | Only with `--sim`: play the records of this synthetic session as live shots (section "Play a synthetic session") |
| `--speed 1` | With `--play`: divide the time between two shots of the session by this value |
| `--data-root FOLDER` | The data root (default `%USERPROFILE%\FlopShot\data`) |
| `--name NAME` | The session name (default `record`) |
| `--continue FOLDER` | Continue the session in this folder that has no end (after a crash). A session that has an end gives an error and the return code 1, and no file changes. `--name` and `--data-root` are not used. Not with `--play`. |
| `--club 7i`, `--ball normal`, `--player NAME` | The current club, ball type and player. Each new record gets them. |
| `--camera-a TEXT`, `--camera-b TEXT` | The USB serial number or a device path of each camera |
| `--no-cameras` | Do not open the cameras |
| `--camera-mode stream` or `trigger` | The mode of the real cameras. Default: `stream`. `trigger` needs the hardware trigger of the controller. |
| `--seconds S` | End the session after S seconds |
| `--opengolfsim` | Switch on the live OpenGolfSim output: it sends the live analysis result of each shot, after its `analysis.json` is on the disk. With `--no-live-analysis` it sends nothing. With `--play` it sends the shots only with `--opengolfsim-send-played`. With `--continue` it sends the shots only if the session is in OpenGolfSim mode; for a session in capture mode a warning tells that the output stays off. To change the mode, continue the session with `flopshot`. To send recorded shots, use `flopshot-opengolfsim-send`. |
| `--opengolfsim-host HOST`, `--opengolfsim-port PORT` | With `--opengolfsim`: the OpenGolfSim host and TCP port. Default: `127.0.0.1` and `3111`. A bad value gives an argument error. |
| `--opengolfsim-send-played` | With `--play` and `--opengolfsim`: also send the shots of the played session. **OpenGolfSim then plays each synthetic shot as a real shot**: use the practice range. Without this option the tool gives a warning at the start and does not send the played shots. Without `--opengolfsim`, this option gives an argument error. |
| `--no-live-analysis` | No analysis of the shots during the session (section "Live analysis") |

The end of the session writes `session.json` with the counts. The last line in the terminal gives the counts too.

## Simulated controller

**The simulated controller is not the firmware.** It follows [the controller link document](../docs/controller-link.md): protocol version 11 (firmware 0.15.1: `set impact_offset_mm` between two shots of an arm, of issue #625, and all that protocol version 10 has), protocol version 10 (firmware 0.14.0: `club_auto` 2, `impact_offset_mm` and `mic_early_us` of issue #546, and all that protocol version 9 has) with `--proto 10`, protocol version 9 (firmware 0.13.0: the settings `club_auto` and `impact_margin_us` of issue #286, and all that protocol version 8 has) with `--proto 9`, protocol version 8 (firmware 0.12.0: the club flashes of issue #504, and all that protocol version 7 has) with `--proto 8`, protocol version 7 (firmware 0.11.0: the health of the controller in the `hello` record of issue #429, the settings of the club detector of issue #413, the strobe rule R15 of issue #506, and all that protocol version 6 has) with `--proto 7`, protocol version 6 (firmware 0.8.0: the calibration frames of issue #132, and all that protocol version 5 has) with `--proto 6`, protocol version 5 (firmware 0.7.0: the command `ready extend [seconds]` of issue #50, and all that protocol version 4 has) with `--proto 5`, protocol version 4 (firmware 0.6.1: the microphone blank of issue #162, the setting `mic_blank` and the default pattern of 8 flashes, 1750 µs apart) with `--proto 4`, protocol version 3 (firmware 0.5.0, the tee watcher of issues #53 and #54) with `--proto 3`, or protocol version 2 (firmware 0.4.0) with `--proto 2`. The simulators of protocol 3 and 2 keep the default pattern of their firmware: 3 flashes, 1500 µs apart. The simulated controller has no strobe. It never ignores an edge of the microphone: the fields `mic_blank_us` and `mic_blanked` are always `null` and 0. With club flashes (`club_flash_count` 1 or more), its microphone edge comes 60 ms after a radar trigger. A test can set the attribute `club_mic_delay_us` of `SimController`: another time, or `None` for a shot with no microphone edge, which then has the predicted ball flashes (`ball_predict_us`). With `club_auto` 1, the simulator does not measure the club speed: the attribute `club_speed_mps` gives it (12.7 m/s, or `None` for no value). With `club_auto` 2, `club_pass_after_us` gives the pass time of the one estimate, and `club_estimates` gives more than one estimate for each shot. `tests/test_sim_club_plan.py` compares the times of the flashes with `club_logic.c` for 4000 random shots (it needs a C compiler). A test that passes with the simulated controller does not prove that the firmware operates the same. Do the test again with the controller board.

The test `tests/test_sim_firmware_agree.py` reads the source of the firmware (`software/firmware/main`) as text and compares it with the simulated controller: the settings (name, range, default), the limits, the constants of the protocol, the refusals of `set`, the names of the states, of the arm modes and of the triggers, and the texts of `status`, `ball` and `shot`. It also compares the state words that the firmware update uses. If you change one of these in the firmware, change the simulated controller also. `set`, `ready` and `dump` accept only the numbers that the firmware accepts: digits only, no sign, no `_` and no exponent. The command `shot` only shows the state of the sequencer and the last shot. It starts no shot. `ready extend [seconds]` extends a normal arm that runs, as a user extension. It never arms: in IDLE, in bench arm, and after a fault, a `stop` or the end of the arm time, it is refused. With `--proto 4`, `--proto 3` or `--proto 2`, it is refused in each state and it changes nothing, as with the old firmware.

The test `tests/test_firmware_contract.py` compares the records and the acks. It compiles the host test of the firmware (`software/firmware/test/test_host.c`) and gives each record line of the C code to the parser of the app. It also compares the fields of each record type, their sequence and their JSON types with the lines of the simulated controller. With no C compiler (`gcc`, `cc`, `clang` or the variable `CC`), pytest skips these tests. The other tests of the file need no compiler: for each command that the two have, they compare the `text` of the `ack` of the simulated controller with the texts of the firmware source, for good, refused and wrong inputs. They do not compare the texts of `info` and `help`.

**These tests do not run the C code of a command.** A table in the test file, made by hand from the source, tells which text belongs to a command in a state, and the value of `ok`. Thus the tests find a changed text of the firmware, but they do not find a changed `ok`, a changed condition for a text, or one more line in an answer. If you change one of these in the firmware, change the table and the simulated controller by hand.

The simulated controller does not have these commands of the firmware: `radar`, `flash`, `arm`, `pins`, `bank`, `hold`, `flashtest` and `selftest`. It refuses them: `ok` is `false` and the text is "Refused: Only the firmware has the command 'x'. The simulated controller does not have it." The firmware does these commands, or refuses them with a different text.

`calframes [frames]` (protocol version 6) gives 1 to 8 calibration frames, 255 ms or more apart. Each frame is one camera trigger with one sequence of calibration flashes. Three settings give the sequence:

| Setting | Default | Range | Function |
| --- | --- | --- | --- |
| `cal_flash_count` | 8 | 1 to 16 | Calibration flashes in one calibration frame |
| `cal_flash_width_us` | 40 µs | 1 to 40 µs | Time of one calibration flash |
| `cal_flash_period_us` | 1500 µs | 401 to 100000 µs | Start of one calibration flash to the start of the next |

The command operates only in a normal arm with `ball_gate` 1 and with the ball gate closed. It never arms, it does not change the end of the arm time, and it does not open the ball gate. The simulated controller enforces rule R14 as the firmware does: 250 ms or more between the calibration sequences, and a maximum of 16 in each 60 s. A `stop` and a new `ready` do not give a new budget. Only a restart does. The watch frames stop during the calibration frames and start again after them. The records are `cal` (start and end) and `calframe` (one for each frame). With `--proto 5` or less, the command is not known. As in the firmware, a late frame moves the frames after it, and a frame after the first one that is more than 62.5 ms later than its due time ends the frames. The camera triggers before and after a command are one watch period or more apart. A `stop`, a `disarm`, a fault or the end of the arm time in a frame, also in the last one, gives a `cal` end record with `complete` `false`. In a test, the hook `cal_late_us` of `SimController` makes a frame late, and the hook `on_cal_frame` of `SimController` tells the time, the index and the command number of each camera trigger. With cameras in stream mode (`stream`), the simulated controller does as the real one did in the trial of issue #527: with `camera_sync strobe` a shot, a watch frame and a calibration frame get no shutter signal and no flash, with `delay` they get their flashes. The hooks `on_cal_flashes` and `on_watch_flash` give the times to the test cameras in stream mode (`sim/stream.py`), which show the scene in the frames that have a flash.

The simulated controller does not model these parts of the firmware. A test that needs one of them must use the controller board:

- A fault that stays latched. If the bank voltage is below the limit for more than 1 s during an arm, the firmware refuses each `ready` until a restart, and `status` shows `fault`. The simulated controller accepts `ready` after each fault, and `status` shows `disarmed`.
- A `ready` directly after `stop`, before the sequencer is IDLE. The firmware refuses it. The simulated controller goes to IDLE at once and arms.
- A `trig` directly after `stop`, before the sequencer is IDLE. The firmware can answer "Manual trigger.", but no flash comes. The simulated controller refuses it, as in IDLE.
- The short text of the line `Last fault` of `status`. The simulated controller shows the full text of the `fault` record.
- The console text of a request. The firmware also writes the answer of a request (`@<n> <command>`) to the console, and a line at the end of a dump. The simulated controller sends only the `ack` (and, for `help`, the console text).
- The line editor of the console (backspace, Ctrl-C, escape sequences, characters that are not ASCII) and the quotes in a command. The simulated controller ignores a tab and the other control characters, as the firmware does.
- The reason of a refused `ball present` in a shot or in the lock-out after a `disarm`, a `stop` or the end of the arm time. The simulated controller answers "The sequencer is IDLE. The ball gate is only in a normal arm." The firmware tests the state of the sequencer, not the arm. It answers "A shot or the lock-out is in progress.", or "The ball gate is off (ball_gate 0).", or in bench arm "A bench arm has no ball gate." `ok` is `false` on the two sides.
- The rounding of `radar_threshold` in the answer to `set`, when the third decimal is an exact half. For `set radar_threshold 6.125`, the text of the firmware has `6.12` and its `get` record has 6.13. The simulated controller has 6.13 in the two.
- The report of the board in the answer to `info`. The simulated controller sends one line that tells that it is not the firmware.
- The small differences of the shutter times between the calibration frames, and a calibration frame that starts late. In the simulated controller, the shutters always open after the same time, and each camera trigger has its due time. Only the test hook `cal_late_us`, or a frame before it with a long flash sequence, makes a frame late. A slow computer does not: the simulated controller then sends the records late, but with their planned times, and the command does not end.
- The count `gated` of the `watch` records for a radar or microphone trigger during the calibration frames. The firmware counts it after the frames, thus the new `watch` records contain it. The simulated controller counts it at once, and no `watch` record contains it.
- The time of the `shot` record with a long flash pattern or a long shutter time-out. The firmware sends the record after the last flash, and after the shutters closed or the time-out passed. The simulated controller sends it `radar_post_ms` + 30 ms after the trigger.

The simulated controller is a TCP server on the computer. The capture app and the link check tool connect to it in place of the serial port.

Start it in a terminal:

    uv run flopshot-sim

It listens on `127.0.0.1:7878`. Push Ctrl+C to stop it.

| Option | Function |
| --- | --- |
| `--port 7878` | The TCP port |
| `--shot-every 15` | A radar shot each 15 s while the controller is in READY |
| `--seed 1` | The same boot value and the same noise at each start |
| `--bank-mv 14980` | The bank voltage in mV. Normal arm needs 13000 to 15800. |
| `--no-cameras` | No shutter signals. With `camera_sync strobe`, the shots have no flash. |
| `--reset-on-connect` | The controller restarts at each connection, as a reset by DTR or RTS |
| `--drop radar:3,7` | Do not send the 3rd and the 7th `radar` line. Use `text` for console text. |
| `--corrupt radar:5` | Cut the 5th `radar` line in the middle (broken JSON) |
| `--drop-probability 0.01` | Drop each line with a probability of 1 % |
| `--rate 250000` | Send a maximum of 250 000 bytes per second |
| `--line-delay-ms 5` | Wait 5 ms after each line |
| `--busy-wait-ms 600` | A busy port: during a dump, each `ack` and each `state` record waits 600 ms behind the dump lines. With more than 600, the record is dropped after 600 ms, as in the firmware. The `ack` of `dump` does not wait behind its own dump. The simulator does not model the wait of the console text in the firmware (500 ms more at most), thus an `ack` of the firmware can come later than here. Use it with a slow link, for example `--rate 40000`. |
| `--ack-delay get:300` | Send the `ack` of `get` 300 ms late |
| `--restart-every 60` | Restart the controller each 60 s (new `boot` value, the clock starts again near 0) |
| `--restart-disconnect` | Close the connection at each restart, as the USB port that disappears |
| `--fault-after 30` | Send a `fault` record 30 s after the start |
| `--silent` | Give no answer from the start. The connection stays open. |
| `--silent-after 30` | Give no answer from 30 s after the start. Not together with `--silent`. |
| `--health-fail radar,mic` | The `hello` record reports a start failure of these parts (`adc`, `strobe`, `link`, `camera`, `mic`, `radar`, `sequencer`, `dump`). The parts still operate. Only with protocol versions 7 to 10. |
| `--reset-reason brownout` | The reason of the last reset in the `hello` record (default `power_on`). Only with protocol versions 7 to 10. |
| `--silent-for 20` | With `--silent` or `--silent-after`: answer again after 20 s |
| `--proto 2` | Simulate the old firmware 0.4.0 (protocol version 2): no watch frames, no ball gate. The default is 11. |
| `--proto 3` | Simulate the firmware 0.5.0 (protocol version 3): no setting `mic_blank_after_us`, no fields `mic_blank_us` and `mic_blanked`. |
| `--proto 4` | Simulate the firmware 0.6.1 (protocol version 4): no command `ready extend`. |
| `--proto 5` | Simulate the firmware 0.7.0 (protocol version 5): no command `calframes`, no settings `cal_flash_count`, `cal_flash_width_us` and `cal_flash_period_us`. |
| `--proto 6` | Simulate the firmware 0.8.0 (protocol version 6): no fields `reset` and `failed` in the `hello` record, no settings of the club detector (`radar_detector` and the five settings of v1). |
| `--proto 7` | Simulate the firmware 0.11.0 (protocol version 7): no club flashes, no settings `club_flash_count`, `club_flash_period_us`, `club_delay_us` and `ball_predict_us`. |
| `--proto 8` | Simulate the firmware 0.12.0 (protocol version 8): no settings `club_auto` and `impact_margin_us`, no fields `club_speed_mps` and `impact_pred_us`. |
| `--proto 9` | Simulate the firmware 0.13.0 (protocol version 9): no `club_auto` 2, no settings `impact_offset_mm` and `mic_early_us`, no fields `club_pass_us` and `mic_early_ignored`. |
| `--proto 10` | Simulate the firmware 0.14.0 (protocol version 10): `impact_offset_mm` changes only while the strobe is not armed. |

Do the command `uv run flopshot-sim --help` for all the options.

**The fault "silent"** simulates a controller that does not answer while the port stays open. While it is on, the simulated controller sends nothing: no `ack`, no record, no console text and no `dump` line. It does not close the connection, and a new connection is also silent. The lines are lost: when the fault goes off, only new lines go out. A restart of the simulated controller does not set the fault to off. To see the app lose the controller and find it again, do this command:

    uv run flopshot-sim --silent-after 30 --silent-for 20

A test sets the fault with the field `silent` of `SimFaults`, also while the simulated controller runs.

Known limit: the simulated controller still reads and executes the commands. Only the answers are lost. For example, a `ready` that it receives while it is silent arms it. Thus the fault does not simulate a firmware that stopped.

### Replay of a link.log file

The simulated controller can send the received lines of a `link.log` file again, with the original times:

    uv run flopshot-sim --replay ..\docs\examples\shot-record\2026-12-20_143005_example\link.log --speed 1

In replay mode, the simulated controller ignores the commands.

## Link check (controller board on the desk)

The tool `flopshot-link-check` examines the link to the controller. It sends only these commands: `info`, `clock`, `get`, `dump` and `stop`. **It does not arm the strobe and it does not give flashes.**

1. Connect the USB port of the ESP32-S3 to the computer.
2. Find the port in the Windows Device Manager, under "Ports (COM & LPT)". The name is "USB JTAG/serial debug unit" or "USB Serial Device".
3. Close all other programs that use the port, for example the esptool-js page or a serial terminal.
4. Open a terminal in the folder `software\host`.
5. Do the command (use your port name):

        uv run flopshot-link-check --port COM5

6. Read the summary. The tool also writes two files in the current folder: `link-check_<time>.json` (all numbers) and `link-check_<time>.log` (all lines, in the `link.log` format).

The tool reports:

- If opening the port resets the controller. The tool opens the port two times and compares the `boot` and `now_us` values of the `hello` records.
- The `hello` record.
- The round-trip time of 50 `clock` requests: minimum, median and maximum.
- The result of `get`.
- A dump of 10 s: the transfer time, the bytes of text per second, and the seconds of radar data per second. The tool sends `stop` when half of the dump has arrived, and reports the time to the `ack` of `stop`.
- On Windows: the result of the request for a larger receive buffer (1 MiB) of the port driver. "requested" means that Windows accepted the request. The driver can ignore it.

The firmware 0.3.0 has protocol version 1. With it, the tool reports only the reset check and the `hello` record. The other checks need firmware 0.4.0 (protocol version 2).

The tool opens the port with DTR and RTS off (not asserted). If the controller resets when the port opens, try the other states and compare the results:

    uv run flopshot-link-check --port COM5 --dtr 1 --rts 0
    uv run flopshot-link-check --port COM5 --dtr 0 --rts 1
    uv run flopshot-link-check --port COM5 --dtr 1 --rts 1

If the controller does not answer after a test with other DTR and RTS states, disconnect the USB cable and connect it again. Some combinations of DTR and RTS can put the chip in the ROM download mode.

Send the JSON files to the developers (issue #24).

To do the check with the simulated controller, start `uv run flopshot-sim` in a different terminal, then do the command:

    uv run flopshot-link-check --tcp 127.0.0.1:7878

## Firmware update (flopshot-firmware-update)

The command `flopshot-firmware-update` loads a firmware file into the controller (issue #195). It uses esptool (Espressif). esptool has the licence GPL-2.0-or-later. That licence is compatible with the GPL-3.0 licence of FlopShot.

    uv run flopshot-firmware-update <file> --inspect
    uv run flopshot-firmware-update <file> --port COM5 [--dtr 0|1] [--rts 0|1] [--yes]

The file must be the merged file of `idf.py merge-bin` for the address 0x0 (the firmware README, section "Build", and the CI build). The command refuses all other files, also the application image `flopshot.bin` alone. There is no override. It checks:

- The path is a regular file of 16 MB or less (not a folder, not a device name of Windows such as `CON` or `COM1`). The command examines this before it reads the file.
- The file is an ESP image for the ESP32-S3, with the bootloader at 0x0, the partition table at 0x8000 and the application at the address of the factory partition. That address is a multiple of 0x10000, at 0x10000 or later.
- The checksum and the appended SHA-256 of each image (ESP-IDF appends it to the bootloader and to the application; an image without it is refused), the MD5 entry of the partition table (ESP-IDF writes it; a table without it is refused), the length of each segment (a truncated file), the size of the file against the flash size of the image header, the size of the application against its partition.
- After the end of the application, the file has only 0xFF bytes (a file of `merge-bin --pad-to-size` passes).
- The application description: the project name is `flopshot`, and the version has the form `0.6.0`.
- If a file `<file>.sha256` is next to the file (the CI build gives one), the SHA-256 of the file must agree with it. The command takes the first value of 64 hex digits in that file. It reads the files of `sha256sum` (also with `*name`), the output of PowerShell `Get-FileHash` and a file of PowerShell `>` (UTF-16).

Limits by design (the check cannot see these):

- The command does not compare the bootloader with a FlopShot bootloader. A different ESP32-S3 bootloader with a FlopShot application is accepted.
- The project name `flopshot` is the only identity of the application. A different program with the project name `flopshot` and a correct version is accepted.
- A file that was built before issue #195 has the git hash as its version (for example `8042a2a`). The command refuses it. Load such a file with the esptool-js page (the firmware README).

`--inspect` prints the report of the file (chip, project, version, build date, ESP-IDF version, size, flash size, SHA-256) and stops. It does not open a port.

Without `--inspect` the command:

1. Reads the controller: the `hello` record (firmware version, protocol version) and its state (`status`, `shot`).
2. Without `--yes`: shows the change (for example "firmware 0.6.0 to firmware 0.7.0") and asks you to confirm. A run without a console (for example from a script) needs `--yes`.
3. Refuses the update while the strobe is armed or the sequencer is not IDLE (a session runs). End the session first. If no `hello` record arrives, it refuses the update, except in the recovery case (see "Recovery" below).
4. Sends `stop` (only to a controller that sent its `hello` record), then releases the port.
5. esptool resets the chip into the ROM download mode, checks that it is an ESP32-S3, writes the file at 0x0, verifies it and resets the chip.
6. Waits for the port to come back (up to 30 s), reads the `hello` record, and compares the firmware version with the version of the file. It also checks that this app supports the protocol version.

**The command does not arm the strobe and does not give flashes.** It sends only `info`, `clock`, `status`, `shot` and `stop` to the firmware. Before a `hello` record arrives, it sends only `info` (three times or less).

Close the capture app and all other programs that use the port before the update. You can cancel only at the confirmation. When the write starts, the command ignores Ctrl+C until the write ends: a cut write leaves a controller that does not start. Do not disconnect the controller while esptool writes.

**NOTICE: The strobe rules of the firmware do not operate while the chip is in reset and in the ROM download mode. In this time, the 10 k pull-down resistors of the timing and strobe board (rev N) hold the flash command FLASH_CMD (R31, GPIO8) and ARM (R32, GPIO9 through R102) low. This is not measured yet. Until FLASH_CMD and ARM are measured on the real timing and strobe board during the reset into the download mode, the write and the restart, fit the SAFE shunt (J10 pins 1-2) for every firmware update. Park it again (pins 2-3) after the update.** The command does not ask for this. It prints the instruction after the file report.

The settings of the firmware are in RAM only (`main/settings.c` does not use NVS). An update loses nothing that a restart does not lose. The capture app sends its settings again after each restart of the controller.

Exit codes:

| Code | Outcome |
| --- | --- |
| 0 | Updated: the controller reports the version of the file (or `--inspect` with a good file) |
| 1 | Failed: the line gives the stage and the reason, and the last lines of esptool |
| 2 | A wrong argument |
| 3 | Refused: nothing was written (a refused file, the strobe is armed, a session runs, no `hello` record outside the recovery case, the port does not open, esptool is missing, no `--yes` without a console) |
| 4 | Written and verified, but the version is not confirmed: no `hello` after the reset, or a different version |
| 5 | Written, but this app does not support the protocol version of the new firmware |
| 6 | Cancelled at the confirmation. Nothing was written. |

### Recovery

- If no `hello` record arrives, the strobe state is not known. The command continues (recovery: an empty board, a damaged firmware, a board in the ROM download mode; the ROM download mode does not need the firmware) only if both are true:
  - The port is the USB Serial/JTAG port of the ESP32-S3: USB VID:PID 303A:1001 ("USB JTAG/serial debug unit" on Windows). The command reads this from the list of the ports of the system. It does not open a port for this.
  - The port sends nothing: not one byte in the 5 s of the wait for the `hello` record.

  Then the command shows a warning before the question: it cannot read the strobe state, the reset by esptool takes the firmware off the pins, and fit the SAFE shunt. It sends no `stop`.
- If the port sends text but no `hello` record (an old firmware such as 0.1.0 or 0.2.0, or an unknown program), the command refuses the update. Load the firmware in another way: fit the SAFE shunt, push the BOOT button and hold it, push and release the RESET button, release the BOOT button, then use the esptool-js page (the firmware README, section "Load the firmware without ESP-IDF").
- If the port is silent and it is not 303A:1001 (for example the UART connector of the board: it is silent while the firmware is armed on the USB connector), the command refuses the update. The text gives the description and the USB numbers of the port. Select the port of the connector marked USB, not UART.
- If esptool cannot connect ("The chip does not answer"): hold the BOOT button, push and release the RESET button, then release the BOOT button. Then do the command again.
- esptool resets the chip also after a failed write or a failed verification. Then the chip is not in the ROM download mode. If the write failed after it started, the flash possibly holds only a part of the file: the bootloader does not start the damaged application, and the controller sends no `hello` record. Do the command again. If the command then refuses the update (text without a `hello` record) or esptool cannot connect, do the BOOT and RESET steps above first. Only after a failure before the write (a wrong chip) or after a lost port is the chip probably still in the ROM download mode: the command says so.
- If the version is not confirmed (code 4): push the RESET button and look at the link status. If the controller does not answer, do the command again.
- First run on hardware (12 December 2026, the controller board alone, Windows 10): the controller had the bring-up build 0.1.0, which answers `info` with text. The command refused the update, as designed. Then the chip was put in the ROM download mode (the same state as after the BOOT and RESET steps). The command took the recovery path, wrote and verified the file of 0.6.0, and the controller came back and reported 0.6.0 (exit code 0). Thus, for an old firmware, the esptool-js page is not necessary: after the BOOT and RESET steps the port is silent, and the command continues. The tab "Firmware" of the app was not used in this run.

### The Firmware tab of the capture app

The page `Settings` of the capture app has the section "Firmware" (issue #195; [capture app design](../docs/capture-app-design.md), section 10.2). It does the same steps and has the same notes as the command (the same checks of the file, the same refusals, the NOTICE above, the same recovery steps). The differences:

- The tab shows the NOTICE as plain text: fit the SAFE shunt (J10 pins 1-2) for every firmware update until FLASH_CMD and ARM are measured on the board, and park it again (pins 2-3) after the update. The confirmation window has the same instruction in one line.
- The tab shows the firmware and the protocol version of the controller from the link of the session. It opens no port for them. If the port is open and no `hello` record came (PORT OPEN), the tab tells the rule of "Recovery" above and the USB identity of the port (from the list of the ports of the system, no open). A port that is not 303A:1001 stops the Update button: the update would refuse it.
- "Select file..." opens a file window. The app keeps the last folder. Nothing comes from the network.
- The Update button operates only with a good file, while a session runs with a real controller on a serial port, while the strobe is not armed and the controller confirmed the last stop, and while esptool can run (not in a packed app, esptool installed). Next to the button the tab gives each reason that it does not operate. With `--sim` the tab says that the simulated controller has no firmware to load.
- You do not close the capture app first: after the confirmation, the app releases the port (it refuses while the strobe is armed or a shot record is open), runs the update in a worker thread and connects to the controller again at the end. The tab shows a progress bar and the stage. Cancel operates only before the write.
- While the update runs, the app does not arm, does not end the session and does not close.
- While the port is released, the top bar shows "Controller RELEASED (firmware update)", and the app does not send settings commands. When the update ends, the status shows "The app connects to the controller again." at once, also if the controller does not come back.
- At the end the tab shows the outcome, "Show details" (the notes and the lines of esptool) and, after a failure, a recovery text that follows the state of the chip: "probably still in the ROM download mode" (push Update again), or "the state of the chip is not known" (if the controller then sends no `hello` record: fit the SAFE shunt, do the BOOT and RESET steps, push Update again). After a failed write or verification esptool reset the chip: the outcome text tells what to do, and there is no recovery text. The message area of the main window gets one line.
- The session after an update: the controller restarts with its default settings. When the app takes the port back, it finds the restart, measures the clock relation again and sends the session settings again (capture app design, section 7.2). If the new firmware renamed a setting, the app shows an error message for that setting. `session.json` keeps the `hello` record of the old firmware, and the shot records after the update have the new firmware version. After UPDATED the tab tells you to end the session and start a new session before you record shots.
- Without a session the section does not update: use the command.

The module `flopshot.firmware` has the code (`inspect_image`, `read_controller`, `update_firmware`). It does not import Qt. It does not import esptool: it starts esptool as a separate process, so the app operates without esptool. Without esptool the update refuses with the text "The program esptool is not installed". The process is `python -I -m esptool` (isolated mode: an `esptool` folder in the current folder or on `PYTHONPATH` does not replace the installed esptool), in the temporary folder of the file, without the `PYTHON*` and `ESPTOOL_*` environment variables. The command needs esptool 5 (`esptool>=5.0,<6`): its texts are compared with the source of esptool 5.7.0. A packed app (for example PyInstaller) cannot start esptool this way: it refuses the update with a plain text.

## OpenGolfSim output test

The first plugin test does not need the timing board or the golf cameras. It sends a line-delimited JSON shot to OpenGolfSim Developer API port 3111.

In one terminal, start a test receiver:

    uv run flopshot-opengolfsim-test --receiver --host 127.0.0.1 --port 3111

In another terminal, send a known shot:

    uv run flopshot-opengolfsim-test --send --host 127.0.0.1 --port 3111 --ball-speed 150 --vla 12.5 --hla -2.5 --spin 2500 --spin-axis -3.2

The test receiver prints the JSON it receives and echoes the shot line. The sender prints the response it receives.

The protocol and current spin assumptions are in [OpenGolfSim shot output](../docs/opengolfsim-output.md).

## Send a recorded session to OpenGolfSim (flopshot-opengolfsim-send)

    uv run flopshot-opengolfsim-send <session folder> [--records 3-10] [--host 127.0.0.1] [--port 3111]
                                     [--timeout 2] [--gap 5] [--analyse] [--dry-run] [--again]
                                     [--allow-estimated] [--missing-hla-as-zero] [--spin-if-none RPM]

The command sends the current analysis result of each shot record of a recorded session to OpenGolfSim. This is an explicit action of the user. It is not the live output of the app, which sends only `analysis.json` with the origin `live`. The rules are in [OpenGolfSim shot output](../docs/opengolfsim-output.md), section 8. `python -m flopshot.output.session_send` is the same command.

| Option | Meaning |
| --- | --- |
| `<session folder>` | One session folder. |
| `--records` | Only these record numbers, for example `3-10` or `1,4,7-9`. Default: all. |
| `--host`, `--port` | OpenGolfSim. Default: `127.0.0.1`, `3111`. |
| `--timeout` | Seconds to connect and to wait for the answer. Default: 2. |
| `--gap SECONDS` | The wait between two sent shots, 0 to 60. Default: 5. No wait after the last shot and none with `--dry-run`. OpenGolfSim very probably cannot play shots that arrive together. The right value is not measured on OpenGolfSim yet. |
| `--analyse` | First do the analysis (the code of `flopshot-analyse`) for each selected shot record without a result. It takes the session lock and writes result files. |
| `--dry-run` | Print each shot line that the command would send. Open no connection. |
| `--again` | Also send the shots that the app sent before. Default: they are skipped. |
| `--allow-estimated` | Also send an estimated ball speed, VLA and HLA, and a result `partial`. Default: measured only. |
| `--missing-hla-as-zero` | Send a record without HLA (status `none`) with HLA 0. Default: not sent. |
| `--spin-if-none RPM` | Send this spin rate (0 to 15000 rpm) for a record without spin rate. Default: not sent. After a bounce on the mat the spin is always 0, with or without this option. |

**The command skips a shot that the app sent before** (the event `opengolfsim_send` of `events.jsonl` tells it). The line of a shot whose send had a fault tells that OpenGolfSim possibly has it, and a warning tells if events cannot be read. But the command keeps no record of its own sends. If you start it two times on records that the app did not send, OpenGolfSim gets each shot two times. Use `--records` to send only the shots that are not in OpenGolfSim.

The command never sends a missed-shot record, a record with the label false trigger or bad capture, a record whose trigger is not `radar` or `mic` (a manual trigger, no trigger, an unknown trigger), a failed result, or a result of an unknown origin. A spin axis with the status `none` goes as 0 (pure back spin). Without `--analyse` the command only reads the session.

Exit status: 0 when each selected shot record was sent (or, with `--dry-run`, would be sent) or was skipped because the app sent it before; 1 when a shot record was not sent, a send failed, a selected record number is not in the session, or a shot arrived but the answer of OpenGolfSim was not understood (then the line says: look in OpenGolfSim before you send it again); 2 for a bad argument; 3 when the session cannot be used.

### From a synthetic session to OpenGolfSim

1. Write a synthetic session. The command prints the session folder.

       uv run flopshot-synth session data --seed 7 --shots 3 --scale 0.25

2. Do the analysis. Each record gets `analysis.json` with the origin `replay`.

       uv run flopshot-analyse data\<session folder>

3. Send the results. Start OpenGolfSim first. Add `--dry-run` to see the shot lines without a send. Each run sends the shots again.

       uv run flopshot-opengolfsim-send data\<session folder> --allow-estimated --missing-hla-as-zero

With small images (`--scale 0.25`) the analysis gives most values with the status `estimated`, and the HLA of some shots has no value: thus the example needs `--allow-estimated` and `--missing-hla-as-zero`. Without them the command prints the reason for each record and sends nothing. `--analyse` in step 3 does step 2 in the same command.

## The check of the wheel in CI

The other checks run the app from the checkout. The workflow "Capture app wheel" (`.github/workflows/host-wheel.yml`) tests the built package. It fails when a file of `src/flopshot` that git tracks is not in the wheel (a module or a data file), when the wheel has a file that git does not track, when a module cannot be imported (for example because its package is not in the dependencies), and when a step below fails. It does not find a fault that shows only in a function that no step calls, for example an import in that function of a package that is not in the dependencies. It runs on Windows and on Linux for each pull request and each push to `main` that changes `software/host` or the workflow, and by hand. The release workflow does the same check with the files of the release. The job on Windows tests the wheel with the compiled kernels, and the job on Linux tests the wheel for each system. The job on Linux also runs the tests of the crate `native`, and the job on Windows those of the crate `native/capture`.

The script `tools/wheel_smoke.py` does the check:

1. It compares the files of the package in the wheel with the files that git tracks in `src/flopshot` (`--source`). A missing file and an extra file are errors, and the message names the files. The file of the commit (`_build_commit.txt`) and the compiled libraries are the permitted extra files. Without `--source` (no checkout), the script tells that it skipped this step.
2. It makes a new environment out of the checkout and installs the locked dependencies with their hashes, then the wheel. These are the steps of a user (section "Install from a release"). `pip check` tells if the wheel needs a package or a version that is not in the lock.
3. It runs each command of the installed package with `--help`, then `flopshot --version` and `flopshot --env`. The list of the commands comes from the package: a new command is tested with no change of the script. With `--kernels compiled` or `--kernels numpy`, `flopshot --env` must tell that the installed app uses this code. With `compiled`, a short calculation with each compiled kernel must also give the bits of the NumPy code of the installed app. With `--reader compiled` or `--reader none`, `flopshot --env` must tell that the installed app has the compiled reader of the stream cameras, or that it has not; with `compiled`, the open of a camera that cannot exist must give an error of Windows.
4. It imports each module of the installed package, in one process with no screen. The packages of the extra `vlm` are not installed: the app runs without them, thus a module that needs one of them for its import is an error (the modules of `flopshot.vlm` import them in functions).
5. It loads the code of the main window with no screen (`QT_QPA_PLATFORM=offscreen`). It does not open the window: the window reads the settings of the user, and it has no option to end by itself.
6. It records a session of 11 s with `flopshot-record --sim`. The session must have `session.json` and at least one record with `shot.json`.
7. It compares the commit in the wheel and in the records with the commit of the build (`--expect-commit`). If there is no commit, it shows a notice; with `--require-commit`, this is an error.

The script uses only the simulated controller. The commands get a home folder in the work folder, and none of them reads the settings of the app. A command that does not end is stopped at a time limit with all the processes that it started, and the script shows its output. To run the check by hand, in this folder (Windows PowerShell; the work folder must be new or empty):

    uv build --out-dir dist
    uv export --quiet --locked --no-dev --no-emit-project --format requirements-txt --output-file dist\requirements.txt
    uv run --no-project --python 3.13 python tools\wheel_smoke.py (Get-Item dist\*.whl) --requirements dist\requirements.txt --source src\flopshot --work $env:TEMP\wheel-smoke

Delete the folders `dist` and `wheel-smoke` after the check.

## Tests and checks

    uv run pytest
    uv run ruff check
    uv run ruff format --check

`uv run pytest` runs all tests. On one computer that takes 35 minutes or more, so the tests have three tiers. The tests keep their rendered frames in a cache on the disk, and a core set of frames is in the repository: see the two sections after the tiers.

### The tiers of the tests

| Tier | Command | What it runs | When |
| --- | --- | --- | --- |
| Light | `uv run pytest -m light` | The fast tests: each test that took less than 0.2 s in the full run that made the list, and the 3 fastest tests of each test file if they took less than 1 s. The time is here the own time of the test, plus the setup time of each module or session fixture that it uses, also when an earlier test made the fixture. A test that measures a time (a time limit fails on a busy computer) is not a light test. A test that is slow in a run of only the light tests is not a light test (see below). `uv run pytest -m light --collect-only -q` prints the tests and their number. Some test files have only slow tests and thus no light test. Some tests have the mark `light` in their file (for example `test_core_set.py`, `test_no_qt.py`). | During the work, and for each push of a pull request (GitHub, mandatory). |
| Changed | `uv run pytest` with the files that the command below prints | All tests of each test file that can see a changed file. | Before a pull request is ready, and for each push of a pull request (GitHub, in up to 4 groups at the same time). |
| Full | `uv run pytest` | All tests. | Each day on `main` (GitHub, workflow "Capture app full tests"), and by hand when a change is wide. |

The test files of the changes of your branch against `main`:

    uv run python tests/tiers.py select --base origin/main

The command prints the test files on one line. Give that line to `uv run pytest`. It reads the imports of each file of `src/flopshot` and of `tests`: a changed module selects each test file that can load it, directly or through other modules. A changed module of `src/flopshot` that no test file can load (for example a new module that only a command runs) selects the test files of its nearest package: the module itself if it is a package, then each package above it, down to the package below `flopshot`. A test file of a package can load the package or a module in it, also in a sub-package (a test file that loads `flopshot.synth.objects` is a test file of `flopshot.synth`). If no such package has a test file, the change selects all test files. The reason in the summary of the job names the module and the package, for example `no test file imports flopshot.synth.study.flashpattern.heldout: the test files of flopshot.synth.study.flashpattern`. The helpers that many test files use (`EXAMPLE`, `wait_item`, `drain`, `record_of`) are in `tests/helpers.py`, not in `conftest.py`: a change of `conftest.py` selects all test files. The simulated OpenGolfSim server of the tests is `SimOpenGolfSim` in `tests/ogs_server.py` (a free port, never 3111; the top of the file tells how to use it). A module of `tests` that `conftest.py` can load, also through other modules of `tests` (for example `core_rig.py`), selects all test files. Each change of a Python file of `tests` also selects `test_tiers.py`, because it examines the paths in all of them (see below). A changed helper of `tests` that no test file imports (for example a helper that runs only as a subprocess) selects all test files. A changed data file of a package (not a Python file) counts as a change of each module of its folder, with the same rule of the nearest package. A data file in a folder with no Python module counts as a change of the module that reads the folder (`DATA_FOLDERS`); a folder that is not in that list selects all test files. A Python module of `src/flopshot` that is gone selects all test files: a test file that still imports it must run. Each change of `src/flopshot` also selects `test_core_safety.py` and `test_core_set.py`, which read all the sources as text (the scans of the safety rules, and the check that no source file names the core set of frames). A change that it cannot follow selects all test files (for example `conftest.py`, `pyproject.toml`, `uv.lock`, the workflows `host.yml` and `host-full.yml`, the actions of `.github/actions`). A data file of `tests/data` (the core set of frames) selects the test files that import `core_set.py`. The top of `tests/tiers.py` gives the complete rules.

A file out of this folder that a test reads selects its test files (`READ_BY_TESTS` in `tests/tiers.py`): `docs/critical-path.md`, `software/docs/shot-record-format.md`, `software/docs/capture-app-design.md`, `software/docs/compatibility.md`, `software/docs/controller-link.md`, the folder `software/docs/vision-benchmark-vision-4`, the folder `software/docs/camera-geometry-study`, `software/docs/vision-flash-pattern-study/contract.md`, the folder `software/docs/vision-marking-pattern-study/ci`, `hardware/ball-marking-jig/dot-pattern-a1.json`, `CMakeLists.txt` of the firmware, and the sources in the folder `main` of the firmware (the comparison of the simulator with the firmware reads them, and the tests of the radar bench compile the detectors in it; `main/main.c` also selects the test of the firmware image), and `test/radar_replay.c`, `test/test_host.c`, `test/run_host_tests.sh` and the folder `test/stubs` of the firmware. A file of the example record selects the test files that make a path to the record. The README and `make_example.py` of the examples select no test; each other file of `software/docs/examples` selects all test files. `CHANGELOG.md` selects `test_release.py`. Other documents select no test. When a test reads a new file out of this folder, add the file to `READ_BY_TESTS` and to the two path lists of `host.yml`: a test of `test_tiers.py`, which runs in each pull request that changes a Python file of `tests`, fails without the entry when the test file makes the path from `__file__`. It does not see a path that a module of `src/flopshot` makes, a path from the current folder or from pytest, and some paths with a hidden part `..`: add the entry by hand for these (the top of `tests/tiers.py` gives the list).

The selection does not see a subprocess, and it sees an import by name at run time only when the module name is a text constant. The full run of each day finds such a fault. When it fails, the workflow opens the issue "Capture app: the full test run failed".

A test file is "serial" if it can load `PySide6`, directly or through the modules that it imports, or if it is in the list `TIME_LIMIT_FILES` of `tests/tiers.py`. A file of that list has a test that compares the time of a calculation with a limit (for example the ball finder in less than 0.1 s), or that counts the frames that a late thread loses. Such a test fails at random while 4 processes use all the processors of a runner (issue #402), thus the file runs with the serial files. Put a new test file with such a test in the list. Each other test file is "parallel". GitHub runs the parallel files of a tier in 4 processes, each file in one process, and then the serial files in one process. The development dependency `pytest-xdist` gives the options `-n` and `--dist`. `uv run pytest` without them stays a run in one process. A local run can also use 4 processes:

    uv run python tests/tiers.py files --kind parallel     prints the parallel files on one line
    uv run python tests/tiers.py files --kind serial       prints the serial files on one line
    uv run pytest -n 4 --dist loadfile <parallel files>

The groups on GitHub are balanced with the times of the test files. In a group, the time of the parallel files counts divided by 4, but not less than the longest parallel file.

Each process of a test run (also each process of `pytest -n`) has one BLAS thread and one OpenCV thread (`tests/blas_rig.py`, issue #582): the processes are the threads. A value of `OPENBLAS_NUM_THREADS` that you set stays. A process that a test starts has the usual threads.

The lists of the tiers are `tests/light_tests.txt` (the light tests) and `tests/test_times.json` (the time of each test file, for the groups). Do not change them by hand. Make them again after a change that adds or removes many tests, or that changes the time of tests. The two lists come from different runs: the light list from a full run without the cache of the rendered frames (a test is a light test only if it is fast when no frame is in the cache), the times from a full run with the cache (as the normal runs).

**To make the light list again:**

1. Start the workflow "Capture app full tests" by hand on your branch with the input `render_cache` set to `off`. Download the artifacts `junit-0` to `junit-3`. Each one has the files `junit-parallel.xml` and `junit-serial.xml`.
2. Make the first list and push it:

       uv run python tests/tiers.py times --only-light --junit <files of the full run>

3. The job "Light" of the pull request then runs only the tests of the new list. Its summary names the light tests that took 3 s or more (the first test of a file also pays for the start of the file, and the runners have different speeds, so the limit is above the limit of the list). If there are such tests, download its artifact `junit-light` (the files `junit-light-parallel.xml` and `junit-light-serial.xml`), make the list again without these tests, and push it:

       uv run python tests/tiers.py times --only-light --junit <files of the full run> --light-junit <files of the light run>

4. Do step 3 again until the summary names no test: when a slow test goes, the next test that uses the same result can become slow. To have fewer runs on GitHub, do this first on your computer with only the test files that the summary names: `uv run pytest -m light --junitxml=light-1.xml <the named files>`, then `uv run python tests/tiers.py light-check --junit light-1.xml`, and make the list again with this file as one more file of `--light-junit`. Give the files of all the light runs to `--light-junit`, not only of the newest one: a test that is not in these files stays in the list, thus a test that an earlier step removed would come back.

Step 3 is necessary because of a limit of the rule. A test that uses a result that an earlier test of its module left (for example a function with `lru_cache`) looks fast in the full run. When the earlier test is not a light test, the light test must make the result itself. The setup time of a shared fixture is not a part of this limit: the property `shared_setup_s` in the JUnit file has it for each test (`tests/shared_setup.py`). The limit of the light run is 3 s and not 0.2 s, because the first light test of a file also pays for the imports and for small results that all the tests of the file share.

**To make the times again:** each full run on GitHub gives the times of its test files as the artifact `test-times` (the file `test_times.json`). The summary of the job "Report" compares them with `tests/test_times.json`, and its last line of the comparison tells if that file must be made again. Then put the file of the artifact in `tests/test_times.json` with a normal pull request. Use a run with the cache on (the daily run) and with no failed group. The command for this file is `uv run python tests/tiers.py times --only-times --output <path> --junit <files of the full run>`.

A new test is not a light test until the list is made again. It runs in the tier "Changed" of its pull request, because its test file is a changed file. The report of the full run of each day lists the light tests that became slow in the full run and the test files without a light test.

GitHub Actions runs lint, format, the tier "Light" and the tier "Changed" on Windows for each pull request that changes this folder (also the example records, the workflow `host-full.yml`, the actions of `.github/actions`, and the files out of this folder that tests read), and for each push to `main` that changes one of them. The job "Light" also runs the small parts of the benchmarks of Vision 4 and Vision 8 with the check of the targets (`--part ci --check`). The job "Compiled kernels" compares the compiled kernels with the NumPy code and tests the compiled reader of the stream cameras. The job `checks` is the result of all of them.

A later push to the same pull request cancels the run of the earlier push (workflow `host.yml`, `concurrency`). A run of a push to `main` is never cancelled, and it does not cancel another run. In a cancelled run the job `checks` fails: a cancelled run never gives a passed `checks`. The check of the newest push is the one that counts. All runs of a pull request share the group: a re-run of an older run cancels the run of the newest push, thus re-run only the newest run. The full run of each day (`host-full.yml`) is not cancelled.

### The cache of the rendered frames

Many tests render synthetic frames (`flopshot.synth`, a ray tracer) only to get a known image with a known truth. The tests keep the result of each render in a folder on the disk (`tests/render_cache.py`). The second run of a test reads the file and does not render.

- **What is kept.** The signal of one camera frame in electrons, before the noise (the result of `Renderer.render_electrons`). The noise and the change to 8 bits are fast and run each time, with the seed of the test. Thus a frame with the cache has the same bits as a frame without it, on the same computer.
- **The key.** The SHA-256 of all the parameters of the render (the scene with each object, the rig, the render settings, the camera, the flashes) and of the renderer sources: the modules that run during a render (`PIXEL_MODULES` of `tests/render_cache.py`), the modules of the app that they import directly (not the file `analysis/types.py`: see the next point), the data files in their folders, the values of the constants of `analysis/types.py` that these modules use, the versions of Python, NumPy and OpenCV, and the type of the computer. A change of one of these gives a different key, thus the cache does not give an image of the earlier state (the limits are in the point "When the cache is not used"). A data file in a sub-folder counts too, if the sub-folder has no Python file. The other files of `src/flopshot/synth` (studies, shot sets, commands) give only parameters: a change of them keeps the cache. When a render module imports one more module, a test fails until that module is in one of the two lists (`PIXEL_MODULES`, or `IMPORTED_BY_PIXEL` of `tests/test_render_cache.py`).
- **The constants of `analysis/types.py`.** The key has the names, the types and the values of these constants, not the hash of the file, because the file changes frequently for other reasons (issue #394). A change of another line of the file keeps the cache. The search is by name: each constant of `analysis/types.py` whose name occurs in the source of a module of the key (in an import, as a variable, as an attribute or as a text) is in the key, from whichever module the name comes. Thus a constant that a render module starts to use is in the key with no change of `tests/render_cache.py`. A different object with an equal name only adds one more value: in December 2026 the key has the 7 constants that the render modules import, and `CAMERAS`. The hash of the whole file is in the key again if a module of the key imports a class, a function or the module itself from `analysis/types.py`, or if it has the name of data of that file that is not a plain constant (for example an array or a table). Then the test `test_the_key_has_the_values_of_the_constants_and_not_the_file` fails and tells the reason. The command `info` shows the constants. The change of the key for issue #394 made each cache start empty one time.
- **Which tests use it.** All test files, with no change of the test: a fixture of `tests/conftest.py` starts the cache for each test module. A render in a different process (a command that a test starts) does not use it. A render in the worker processes of `RenderPool` does.
- **The tests of the renderer always render.** The test files `test_synth_*.py` and `test_render_cache.py` do not get the cache. Put a test of the renderer itself in a file with such a name.
- **When the cache is not used.** If a test replaces code or a value of the render modules at run time (a function, a method also with two underscores such as `__post_init__`, a constant, or an array or a table that it replaces or changes in place; for example `monkeypatch.setattr(Renderer, ...)`), uses a subclass of `Renderer`, or has an object in the scene that cannot be put in the key, that render runs without the cache. An object of a class or a function of the app that is not in the renderer sources (for example of a study) cannot be put in the key: the key would not see the other modules that its code uses. An object of a class from a test file is permitted: the key then also has the source of that test file, but not the modules that the test file imports. A test file whose scene object uses a value or a function of a helper must always render, or the helper must be a render module. Other limits: the cache does not see a change of the fields of a `Renderer` after it was made (for example `renderer.settings = ...`), and it does not see the module values that a function of a test file reads. The search for the constants of `analysis/types.py` does not follow a module that is not in the key: it does not see a constant that such a module gives under a different name (`from flopshot.analysis.types import NAME as OTHER`), a value that it calculates from a constant, or a class or a function of `analysis/types.py` that comes through it. If a module of the key imports `analysis/types.py` by a module name that the code makes at run time (for example `importlib.import_module("..analysis.types", __package__)`), the search sees a constant whose name is in the source, but not a class, a function, or a name that the code also makes at run time. Import the constants directly from `analysis/types.py`, by their names. Make a new `Renderer` for different settings, and put such a test in a file that always renders.
- **Where it is.** The folder of the environment variable `FLOPSHOT_TEST_RENDER_CACHE`, or `<temp folder>/pytest-of-<user>/flopshot-render-cache`. It is not in the repository and not in the user data of the app. The value `off` stops the cache. Each state of the renderer sources has its own folder; the folders of the 2 newest old states are kept, older ones are removed at the start of a run. Only folders with the name of a state (20 hexadecimal digits), or with the name that such a folder gets before its removal (`removed-...`), are removed, also by the command `clear`: other data in the folder stays. A full-size frame is approximately 1 MB. All frames of a full run were 490 files and 183 MB (Linux, December 2026).
- **The files.** A write goes to a temporary file, then a rename: more than one process can use one folder at the same time (test runs, or the processes of `pytest -n`). Each file has a checksum. A damaged file is removed and the frame is rendered again. Each test gets a new array.
- **Commands** (in `software/host`):

      uv run python tests/render_cache.py info                  the folder, the number of files, the size
      uv run python tests/render_cache.py clear                 removes the cache
      uv run python tests/render_cache.py key                   the state of the renderer sources
      uv run python tests/render_cache.py remember              keeps the list of the files (for the workflows)
      uv run python tests/render_cache.py export <folder>       copies the files that are new since then

- **A check of the cache.** With `FLOPSHOT_TEST_RENDER_CACHE_VERIFY=1`, each frame from the cache is also rendered again and compared bit for bit. This is slow; use it after a change of `tests/render_cache.py`.
- **GitHub.** All the jobs of the tiers "Light", "Changed" and "Full" restore the same cache: the newest joined cache of the state of the renderer sources. Each job uploads only the frames that it rendered. The job "Join the render cache" adds them to the joined cache and saves it as a new entry; with no new frame it saves nothing. It also runs when a test failed, but not in a cancelled run, and it is not a part of `checks`. The cache of a pull request is visible only to that pull request. The cache of a run on `main` and of the daily full run is visible to all. Above 1200 MB (two complete types are approximately 530 MB or less) the joined cache starts again with only the new frames. The steps are in `.github/actions/render-cache`. A full run with the input `render_cache` set to `off` does not use the cache and does not change it. The runners have processors of different types. OpenBLAS gives different last bits for a product of matrices on a processor with AVX-512 and on one without it. The geometry of a scene has these bits, thus its key also. A frame whose parameters have the same bits on the two types has one key, and the types share it. Each other frame is in the joined cache one time for each type, and a runner of a type that did not run the test file yet renders it one time. Each job prints its processor and a hash that names the type (`matrix products: ...`): this explains a frame that is not in the cache.
- **The effect (measured in December 2026, Linux, 4 processor cores, all tests).** Without the cache 27 min 20 s; first run with an empty cache 24 min 15 s; second run 18 min 45 s. The first run is also faster, because many test files render the same scenes. The tests of the renderer (approximately 2.5 min of render time) always render.

The last line of a test run tells what the cache did (with `pytest -n`, the sum of all the processes; a process that crashed is not in the sum), for example `render cache <folder>: 812 from the cache, 0 rendered, 0 written, 0 damaged files, 2 renders without the cache`.

### The core set of frames

`tests/data/core` has a small fixed set of frames with known truth, in the repository (plain git, no Git LFS): lossless 8-bit grey PNG files and `manifest.json`. Use it for a test that asks "does the algorithm give the correct answer on this picture". Such a test needs no render.

- **The scenes.** Kind `shot`: the two frames of a shot (a ball in flight at 0.5 m and 0.7 m with different speeds and launch angles, the profiles `default`, `study` and `study-7`, a bright and a dim strobe, a marked ball, a club head, glare; some also through a lens blur). Kind `fixture`: a frame pair of the calibration fixture on the mat (the default rig at 0.5 m and 0.7 m; the rig with turned cameras at 0.6 m with the room behind the mat, at the first place and at 3 other places of the fixture). Kind `room`: the same view without the fixture. Kind `tee`: the most frequent pictures of the tee watcher tests (no ball or one ball in the zone, not lit and lit).
- **The manifest.** For each scene: the kind, the parameters, the truth values that the tests need (the circle of each ball image in each camera, the shot data), and the SHA-256 of each file. Only tests read it. The analysis code gets the frames, never the truth.
- **In a test.** `core_set.scene("flight-d05-0")` gives the frames (read-only arrays), the parameters and the truth. `core_set.shot_setup(params)` gives the rig and the geometry of a `shot` scene (for the calibration input of the analysis). `core_set.fixture_setup(params)` does the same for a `fixture` or `room` scene. The fixture `cached_tee_scenes` takes the tee pictures of the set from the files.
- **The limit.** All files of `tests/data` together are 40 MB at most (decision of the owner, issue #254). A test fails above the limit.
- **Checks.** A fast test compares each file with the SHA-256 of the manifest. It is a light test by a mark in the test file. A test of the tier "Full" only (`test_a_new_render_agrees_with_the_stored_frames`) renders each scene again and compares it with the stored files within a tolerance, so that a change of the renderer that moves the pictures is found. It runs when all tests run (`uv run pytest` with no test file and no `-m`), or with `FLOPSHOT_TESTS_TIER=full` (the workflow of the full run sets it). The text of `core_set.compare_scene` gives the tolerance and the reason.
- **To make the set again** (in `software/host`, on Linux):

      uv run python tests/core_set.py make

  The command reads the parameters of each scene from the manifest, renders it, and writes the files, the truth and the hashes. To add a scene, add its name, kind and parameters to the manifest and run `uv run python tests/core_set.py make <name>`. Make the set again only when the renderer changed on purpose: each file changes then. The last bits of a render are not the same on Windows and Linux, thus the comparison of the full tier is not bit for bit.

## How to make a release

The version of the app is `X.Y.Z`. Its one source is `__version__` in `src/flopshot/__init__.py`: `pyproject.toml` and the metadata of the package read it from there. Between two releases, `main` has a development version `X.Y.Z.devN` (for example `0.1.0.dev0`): the next release is `X.Y.Z`. The tag of a release is `app-v<version>`. The firmware has its own version and its own tag (`firmware-v<version>`, [the firmware README](../firmware/README.md), section "Builds from CI").

The owner makes a release. The example is version 0.1.0.

1. Make a branch from the current `main`. Set `__version__ = "0.1.0"`.
2. In [CHANGELOG.md](CHANGELOG.md), move the lines of "Unreleased" into the part of the version. Keep the heading "Unreleased". Give the version its date: `## [0.1.0] - 2027-01-15`.
3. In [the compatibility table](../docs/compatibility.md), remove the text `(not released yet)` from the first row. For the first release, also remove the sentence "**No release exists yet.**" from the section "Install from a release" of this document: the text of the release has a link to this document.
4. Run `uv run pytest tests/test_release.py`. It compares the version, the changelog and the table. Then open the pull request.
5. After the merge, start two workflows by hand, the second one immediately after the first one, so that they use the same commit. On GitHub, select Actions, "Capture app full tests", "Run workflow", branch `main`. Then make a dry run of the release: select "Capture app release", "Run workflow", branch `main`, and give the tag `app-v0.1.0`. Wait for a good result of the two runs. The dry run does all the checks and builds, and it makes no release. Its files are the artifacts `capture-app-files` and `capture-app-release-notes`: examine them.

    Each run uses the newest commit of `main` at its start. The two runs must have the same commit. The page of a run shows the short commit. These commands show the full commit (`headSha`) and the result of the last runs by hand:

       gh run list --workflow host-full.yml --event workflow_dispatch --limit 3 --json headSha,conclusion,createdAt
       gh run list --workflow host-release.yml --event workflow_dispatch --limit 3 --json headSha,conclusion,createdAt

    If the commits are different (`main` moved between the two starts), start the two runs again.
6. Put the tag on the tested commit: the commit of the two runs of step 5. This is not always the merge commit of the release pull request, and not always the newest commit of `main`. The tested commit must be on `main` and must contain the merge of the release pull request. The two `merge-base` commands must each show `True`. If `main` moved after the runs, put the tag on the tested commit, or do step 5 again for the newest commit. Push only this tag (Windows PowerShell):

       git fetch origin
       git merge-base --is-ancestor <tested commit> origin/main; $?
       git merge-base --is-ancestor <merge commit of the release pull request> <tested commit>; $?
       git tag app-v0.1.0 <tested commit>
       git push origin app-v0.1.0

7. The release workflow "Capture app release" starts with the tag. It refuses a tag that differs from `__version__`, a development version, a version whose heading in `CHANGELOG.md` has no date, and a commit that is not on `main`. It builds the wheel for each system, the wheel for Windows with the compiled libraries and the source package, writes the file of the locked dependencies and the SHA-256 sums, and installs and tests the wheels on Windows and the wheel for each system also on Linux. Then it makes the GitHub release with these 5 files and with the part of the version in `CHANGELOG.md` as the text. The release is public at once: it is not a draft. The workflow does not run the test suite. Examine the release on GitHub.

    If the workflow fails, look if the page "Releases" shows a release for the tag:

    - **There is no release, and the fault is temporary** (for example a network fault): keep the tag. On the page of the run, select "Re-run failed jobs".
    - **There is no release, and the fault is real** (in the code, the version, the changelog, the workflow or the place of the tag): delete the tag on GitHub and on your computer, make the correction on `main` with a pull request, and start again from step 5. You can delete this tag, because it was never a release:

          git push origin --delete app-v0.1.0
          git tag --delete app-v0.1.0

    - **The job "Release" failed after it made a release:** delete that release on GitHub, keep the tag, and run the failed job again.
8. Make a second pull request: set `__version__` to the next development version (for example `0.2.0.dev0`), add the heading `## [0.2.0] - not released yet` below "Unreleased", and add a new first row `0.2.0 (not released yet)` to the compatibility table.

A built package contains the git commit of the build (`flopshot/_build_commit.txt`, written by `hatch_build.py`). The environment variable `FLOPSHOT_BUILD_COMMIT` gives the commit for a build without git. A commit that ends with `-dirty` tells that tracked files had changes: do not publish such a package. `uv build` makes the package in the folder `dist`. The source package contains each file of `software/host` that git does not ignore, also a file that git does not track (the commit does not show this): the release workflow builds a release from a clean checkout, so do not publish a package that you built by hand.

## Rules for the code

- Each pull request that changes the behaviour for a user adds a line to [CHANGELOG.md](CHANGELOG.md).

- Read the design before you change the code.
- The modules out of `flopshot.ui` (for example the parts `link`, `core`, `storage`, `sim`, `cameras`, `output` and `firmware`) must not import Qt. The test `tests/test_no_qt.py` (tier "Light") imports each module out of `flopshot.ui` and fails if a Qt module is loaded. A new module is examined with no change of the test.
- Each pull request: Claude reviews it, then the author merges it. A person merges the pull requests that Claude writes.
