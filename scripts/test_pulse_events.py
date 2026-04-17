#!/usr/bin/env python

import sys

import pulsectl


def on_event(event):
    print(f"Event: {event}", flush=True)
    raise pulsectl.PulseLoopStop


pulse = pulsectl.Pulse("event-test")
pulse.event_mask_set("sink")
pulse.event_callback_set(on_event)

print("Listening for sink events... change volume or mute to trigger.", flush=True)
while True:
    pulse.event_listen()
    for sink in pulse.sink_list():
        volume = round(pulse.volume_get_all_chans(sink) * 100)
        mute = bool(sink.mute)
        print(f"  {sink.description}: volume={volume}%, mute={mute}", flush=True)
