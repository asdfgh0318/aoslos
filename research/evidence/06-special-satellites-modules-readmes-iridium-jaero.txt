== muccc/gr-iridium 200
# GNU Radio Iridium Out Of Tree Module

[![CI](https://github.com/muccc/gr-iridium/actions/workflows/ci.yml/badge.svg)](https://github.com/muccc/gr-iridium/actions/workflows/ci.yml)

This module provides blocks to build an Iridium burst detector and demodulator.

It provides a sample application which can be used to detect and demodulate data from the Iridium satellite network.

You should also have a look at the [iridium-toolkit](https://github.com/muccc/iridium-toolkit).

> :warning: **If you want to build for GNU Radio 3.8**: Make sure to use the `maint-3.8` branch of this repository (i.e. run `git checkout maint-3.8` before installation). Also make sure to check the README.md from that b
== muccc/iridium-toolkit 200
﻿# Simple toolkit to decode & analyze Iridium signals

This collection of tools can be used to parse/decode iridium frames and reassemble higher-level information.

:warning: To use these tools you need raw iridium frames as received/extracted by
 `iridium-extractor` from the [gr-iridium](https://github.com/muccc/gr-iridium) OOT gnuradio module.

## Requisites

 * Python (3.7+) (may work with older 3.x, but this is untested)
 * crcmod

 ### Optional python modules
 These modules are required for some specific tools/features.
 * NumPy (reassembler)
 * matplotlib (iridium-parser --plot & others)
 * astropy
 * skyfield
 * pymap3d
 * pyproj

## License

Unless otherwise noted in a file, everyt
== jontio/JAERO 200
# JAERO

[![build](https://github.com/jontio/JAERO/actions/workflows/ci-windows-build.yml/badge.svg)](https://github.com/jontio/JAERO/actions/workflows/ci-windows-build.yml)

A SatCom ACARS demodulator and decoder for the Aero standard written in C++ Qt

![](images/screenshot-win-main.png)

This program demodulates and decodes ACARS messages sent from satellites to Aeroplanes (SatCom ACARS) commonly used when Aeroplanes are beyond VHF range. Demodulation is performed using the soundcard.
Such signals are typically around 1.5Ghz and can be received with a simple low gain antenna that can be home brewed in a few hours in conjunction with a cheap [RTL-SDR] dongle.

The 600 and 1200 bps SatCom A
