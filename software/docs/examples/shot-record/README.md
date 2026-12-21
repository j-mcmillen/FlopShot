# Example session

This folder contains one example session in the [shot record format](../../shot-record-format.md), version 1.

**The data is synthetic.** The script `make_example.py` made the images and the radar data. They are not from a camera or a radar. Do not use them to measure the system.

The example agrees with the format and with the plan for protocol version 2 of [the controller link](../../controller-link.md). Use it for the tests of the readers and the record parser:

- `records/0001_shot/link.txt` contains the controller lines of the shot. The radar data in these lines is the same as the data in `radar.npy`.
- `link.log` contains the same lines with the computer time. The simulated controller (issue #25) can send it again.
- `records/0001_shot/analysis.json` is an example of the analysis result from two cameras (format, section 12). **Its values are invented.** No analysis program made them. They do not come from the example images or from the example radar data. Do not use them to examine an analysis.

To make the example again (in `software/host`):

    uv run --with pillow python ../docs/examples/shot-record/make_example.py

The script needs `numpy` and `Pillow`. The capture app does not use Pillow, thus `--with pillow` installs it only for this command. The random values are always the same, so the files are the same each time. Exception: with a different version of Pillow, the bytes of the PNG files can be different. The pixels are the same.
