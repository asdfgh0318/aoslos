# Main data website

All data received by TinyGS Ground Stations are showed at our TinyGS website

[https://tinygs.com/](https://tinygs.com/)

At this web you can see:

- [Ground Stations list](https://tinygs.com/stations)
- [Supported satellites](https://tinygs.com/satellites)
- [All data packets received by the community in real time](https://tinygs.com/packets)

At your personal area you can edit some parameters of your Ground Stations remotely.

This is the main data recovery system, but we are developing an API to access data.

# Local data access

You can access to your Ground Station data and configuration via local website at your

<p align="center">
<img src="/doc/images/TinyGS_dashboard.png" width="300">
</p>

Also you can use the serial port of your board to see the basic console.

# TinyGS network architecture

<p align="center">
<img src="/doc/images/TinyGS_architecture.png" width="300">
</p>

# OTA update and Auto Tuning

Once your Ground Station is alive and connected it can be automagically updated with the last version by the server via [OTA](https://github.com/G4lile0/tinyGS/wiki/OTA-Update).

Also the Ground stations can be remote configured automagically ([Auto Tuning](https://github.com/G4lile0/tinyGS/wiki/Radio-Tuning-Guide)) to be able to hear the next satellite pass with the correct settings.

Both systems are optional and you can opt-out at your Ground Station configuration, for example if you want to only support one specific satellite. But we recommend activating both to maintain the network health.

