"""Keep standalone TIK compilation independent of service initialization."""
import os


def environment():
    value = os.environ.copy()
    value['PYTHONPATH'] = os.pathsep.join(path for path in value.get('PYTHONPATH', '').split(os.pathsep)
                                        if path.startswith('/usr/local/Ascend/'))
    return value
