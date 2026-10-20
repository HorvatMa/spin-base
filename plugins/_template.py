"""Template for a new plugin – copy to `my_plugin.py` (files starting with "_"
are not loaded) and delete what you don't need. See README.md → "Writing plugins".
"""
from PyQt5.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from spinview_base import Plugin


class MyPlugin(Plugin):
    name = "My plugin"              # unique; used for settings and ctx.plugin("My plugin")
    description = "What it does"    # shown in Plugins → Manage plugins
    order = 100                     # call/load order (built-ins: 10–900)
    requires = ()                   # e.g. ("Recorder",)
    enabled_by_default = True

    # --- life cycle -----------------------------------------------------------------
    def setup(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.label = QLabel("No frame yet")
        btn = QPushButton("Do something")
        btn.clicked.connect(self.do_something)
        lay.addWidget(self.label)
        lay.addWidget(btn)
        lay.addStretch()
        self.ctx.add_dock(w, "My plugin", "left")
        self.counter = self.settings.get("counter", 0)     # persistent setting

    def teardown(self):
        self.settings.set("counter", self.counter)

    def do_something(self):
        self.counter += 1
        cam = self.ctx.camera
        if cam is not None:
            self.ctx.log(f"Exposure is {cam.get('ExposureTime')} µs")
            # cam.set("ExposureTime", 5000)

    # --- hooks (delete the ones you don't use) ---------------------------------------------
    def on_camera_opened(self, camera):
        pass

    def on_frame_displayed(self, frame):            # GUI thread, ~30 Hz
        self.label.setText(f"frame {frame.frame_id}, mean {frame.data.mean():.1f}")

    # def process_frame(self, frame):               # acquisition thread, every frame
    #     return frame.replace(data=frame.data)     # changes display AND recording

    # def on_frame_acquired(self, frame):           # acquisition thread, every frame
    #     pass

    # def frame_metadata(self, frame):              # extra CSV columns when recording
    #     return {"my_value": 1.0}

    # def recording_metadata(self):                 # stored in _meta.json
    #     return {"counter": self.counter}

    # def display_filter(self, img, frame):          # display only
    #     return img

    # def draw_overlay(self, painter, view):         # image pixel coordinates
    #     pass

    # def on_image_mouse(self, event):               # return True to consume
    #     return False
