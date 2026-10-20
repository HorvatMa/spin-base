"""FLIR / Teledyne Spinnaker backend (PySpin)."""
import time

from ..core.camera import Camera, CameraBackend, CameraInfo, register_backend
from ..core.features import Feature, FeatureType, Visibility, category
from ..core.frame import Frame

try:
    import PySpin
except ImportError:
    PySpin = None


def _ok(fn, node):
    try:
        return bool(fn(node))
    except Exception:
        return False


if PySpin is not None:
    _TYPES = {
        PySpin.intfICategory: (FeatureType.CATEGORY, PySpin.CCategoryPtr),
        PySpin.intfIInteger: (FeatureType.INTEGER, PySpin.CIntegerPtr),
        PySpin.intfIFloat: (FeatureType.FLOAT, PySpin.CFloatPtr),
        PySpin.intfIEnumeration: (FeatureType.ENUM, PySpin.CEnumerationPtr),
        PySpin.intfIBoolean: (FeatureType.BOOL, PySpin.CBooleanPtr),
        PySpin.intfICommand: (FeatureType.COMMAND, PySpin.CCommandPtr),
        PySpin.intfIString: (FeatureType.STRING, PySpin.CStringPtr),
    }


class SpinFeature(Feature):
    """Feature wrapping a GenICam node."""

    def __init__(self, node):
        self.node = node
        self.name = node.GetName()
        self.display_name = node.GetDisplayName() or self.name
        self.tooltip = node.GetToolTip() or node.GetDescription() or ""
        try:
            self.visibility = Visibility(min(int(node.GetVisibility()), 3))
        except Exception:
            self.visibility = Visibility.BEGINNER
        self.type, cast = _TYPES.get(node.GetPrincipalInterfaceType(),
                                     (FeatureType.OTHER, PySpin.CValuePtr))
        self.ptr = cast(node)
        self.unit = ""
        if self.type == FeatureType.FLOAT:
            try:
                self.unit = self.ptr.GetUnit() if self.readable() else ""
            except Exception:
                pass
        self._children = None

    def readable(self):
        if self.type in (FeatureType.CATEGORY, FeatureType.COMMAND):
            return _ok(PySpin.IsAvailable, self.node)
        return _ok(PySpin.IsAvailable, self.node) and _ok(PySpin.IsReadable, self.node)

    def writable(self):
        return _ok(PySpin.IsAvailable, self.node) and _ok(PySpin.IsWritable, self.node)

    def get(self):
        if self.type == FeatureType.ENUM:
            cur = self.ptr.GetIntValue()
            for e in self.ptr.GetEntries():
                ep = PySpin.CEnumEntryPtr(e)
                if ep.GetValue() == cur:
                    return ep.GetSymbolic()
            return str(cur)
        if self.type == FeatureType.OTHER:
            return self.ptr.ToString()
        return self.ptr.GetValue()

    def set(self, value):
        if self.type == FeatureType.ENUM:
            entry = self.ptr.GetEntryByName(str(value))
            if entry is None or not _ok(PySpin.IsAvailable, entry):
                raise ValueError(f"{self.name}: entry {value!r} not available")
            self.ptr.SetIntValue(entry.GetValue())
        elif self.type == FeatureType.INTEGER:
            lo, hi, inc = self.limits()
            v = int(round(value))
            if inc and inc > 1:  # GenICam requires (v - min) % inc == 0
                v = lo + round((v - lo) / inc) * inc
            self.ptr.SetValue(int(v))
        elif self.type == FeatureType.FLOAT:
            self.ptr.SetValue(float(value))
        elif self.type in (FeatureType.BOOL, FeatureType.STRING):
            self.ptr.SetValue(value)
        else:
            raise NotImplementedError(f"{self.name} cannot be set")

    def execute(self):
        self.ptr.Execute()

    def to_string(self):
        try:
            return PySpin.CValuePtr(self.node).ToString()
        except Exception:
            return super().to_string()

    def limits(self):
        if self.type not in (FeatureType.INTEGER, FeatureType.FLOAT):
            return (None, None, None)
        inc = None
        try:
            if self.type == FeatureType.INTEGER:
                inc = self.ptr.GetInc()
            elif self.ptr.HasInc():
                inc = self.ptr.GetInc()
        except Exception:
            pass
        return (self.ptr.GetMin(), self.ptr.GetMax(), inc)

    def entries(self):
        out = []
        for e in self.ptr.GetEntries():
            ep = PySpin.CEnumEntryPtr(e)
            if _ok(PySpin.IsAvailable, ep) and _ok(PySpin.IsReadable, ep):
                out.append((ep.GetSymbolic(), ep.GetDisplayName() or ep.GetSymbolic()))
        return out

    def children(self):
        if self._children is None:
            self._children = []
            if self.type == FeatureType.CATEGORY:
                for f in self.ptr.GetFeatures():
                    if hasattr(PySpin, "IsImplemented") and not _ok(PySpin.IsImplemented, f):
                        continue
                    self._children.append(SpinFeature(f))
        return self._children


def _root(nodemap, title):
    node = nodemap.GetNode("Root")
    if node is None:
        return category(title, [])
    return SpinFeature(node)


def _node_str(nodemap, name):
    node = nodemap.GetNode(name)
    if node is None or not _ok(PySpin.IsAvailable, node) or not _ok(PySpin.IsReadable, node):
        return None
    return PySpin.CValuePtr(node).ToString()


class SpinnakerCamera(Camera):
    def __init__(self, cam):
        self.cam = cam
        self.cam.Init()
        tl = self.cam.GetTLDeviceNodeMap()
        self.name = f"{_node_str(tl, 'DeviceModelName')} (SN {_node_str(tl, 'DeviceSerialNumber')})"
        self._trees = None
        self._processor = None
        if hasattr(PySpin, "ImageProcessor"):   # Spinnaker >= 2
            self._processor = PySpin.ImageProcessor()
            self._processor.SetColorProcessing(
                PySpin.SPINNAKER_COLOR_PROCESSING_ALGORITHM_HQ_LINEAR)
        # live view: deliver the newest frame (changeable in the "Stream" tab)
        try:
            self.set("StreamBufferHandlingMode", "NewestOnly")
        except Exception:
            pass

    def feature_trees(self):
        if self._trees is None:
            self._trees = {
                "Camera": _root(self.cam.GetNodeMap(), "Camera"),
                "Device (TL)": _root(self.cam.GetTLDeviceNodeMap(), "Device"),
                "Stream": _root(self.cam.GetTLStreamNodeMap(), "Stream"),
            }
        return self._trees

    def feature(self, name):
        # direct node lookup is faster than walking the tree
        for nm in (self.cam.GetNodeMap(), self.cam.GetTLDeviceNodeMap(),
                   self.cam.GetTLStreamNodeMap()):
            node = nm.GetNode(name)
            if node is not None:
                return SpinFeature(node)
        return None

    def start(self):
        try:
            self.set("AcquisitionMode", "Continuous")
        except Exception:
            pass
        self.cam.BeginAcquisition()

    def stop(self):
        if self.cam is not None and self.cam.IsStreaming():
            self.cam.EndAcquisition()

    def grab(self, timeout_ms=1000):
        try:
            img = self.cam.GetNextImage(timeout_ms)
        except PySpin.SpinnakerException:
            return None  # timeout: long exposure / waiting for trigger
        try:
            if img.IsIncomplete():
                return None
            return Frame(self._to_array(img), img.GetFrameID(), img.GetTimeStamp(),
                         time.time(), img.GetPixelFormatName())
        finally:
            img.Release()

    def _to_array(self, img):
        fmt = img.GetPixelFormatName()
        if fmt in ("Mono8", "Mono16", "RGB8"):
            return img.GetNDArray().copy()
        if fmt.startswith("Mono"):          # Mono10p, Mono12p, ... -> Mono16
            target = PySpin.PixelFormat_Mono16
        elif fmt.endswith("8"):             # Bayer8, YUV, BGR8 ... -> RGB8
            target = PySpin.PixelFormat_RGB8
        else:                               # Bayer12/16 ... -> RGB16
            target = PySpin.PixelFormat_RGB16
        if self._processor is not None:
            conv = self._processor.Convert(img, target)
        else:
            conv = img.Convert(target, PySpin.HQ_LINEAR)
        return conv.GetNDArray().copy()

    def close(self):
        if self.cam is None:
            return
        try:
            self.stop()
        finally:
            self._trees = None
            self.cam.DeInit()
            self.cam = None  # drop the reference so the System can be released


@register_backend
class SpinnakerBackend(CameraBackend):
    name = "Spinnaker"

    @classmethod
    def is_available(cls):
        if PySpin is None:
            return False, "PySpin not installed (see README: Installing Spinnaker)"
        return True, ""

    def __init__(self):
        self.system = PySpin.System.GetInstance()
        self._cams = None

    def version(self):
        v = self.system.GetLibraryVersion()
        return f"{v.major}.{v.minor}.{v.type}.{v.build}"

    def list_cameras(self):
        if self._cams is not None:
            self._cams.Clear()
        self._cams = self.system.GetCameras()
        out = []
        for i in range(self._cams.GetSize()):
            cam = self._cams.GetByIndex(i)
            tl = cam.GetTLDeviceNodeMap()
            out.append(CameraInfo(self.name, i, f"{_node_str(tl, 'DeviceModelName')} "
                                                f"(SN {_node_str(tl, 'DeviceSerialNumber')})"))
            del cam
        return out

    def open(self, info):
        return SpinnakerCamera(self._cams.GetByIndex(info.id))

    def release(self):
        if self._cams is not None:
            self._cams.Clear()
            self._cams = None
        self.system.ReleaseInstance()
