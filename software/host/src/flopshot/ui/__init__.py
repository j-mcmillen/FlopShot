"""The Qt user interface of the capture app (milestone 4, design sections 8 to 12).

Only this package imports Qt. The capture runs in the core (flopshot.core); the windows talk
to it only through ``CaptureApp`` (commands and outputs), through ``bridge.AppProxy``.
"""
