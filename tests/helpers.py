from unittest.mock import MagicMock


def make_sink(name, description, index=0, mute=0, node_id="42"):
    sink = MagicMock()
    sink.index = index
    sink.name = name
    sink.description = description
    sink.mute = mute
    sink.proplist = {"object.id": node_id}
    return sink
