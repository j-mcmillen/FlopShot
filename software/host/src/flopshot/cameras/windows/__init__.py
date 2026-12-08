"""Windows device access with ctypes only: DirectShow, Media Foundation and PnP.

The modules import on all platforms. The functions that call Windows raise
`ComUnavailable` on other platforms.
"""
