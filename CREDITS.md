# Credits

Third-party work in Gold Coast, and its license. Everything else (the code,
the models, the colors) is made for the game, in this repository.

## Code

- **Nakama client for Godot** by Heroic Labs: talks to the game's Nakama
  server (accounts, cloud saves, multiplayer).
  - Source: https://github.com/heroiclabs/nakama-godot (commit `6dc7b39`, 2026-09-22)
  - In: `gold-coast/addons/com.heroiclabs.nakama/` (the Nakama part only; the
    Satori and C# parts are left out)
  - License: Apache License 2.0 (`gold-coast/addons/com.heroiclabs.nakama/LICENSE`)

## Server

- **Nakama** by Heroic Labs, the game server (Apache License 2.0), and
  **PostgreSQL**, its database (PostgreSQL License). Both run from their
  official Docker images (`server/docker-compose.yml`); neither is copied into
  this repository.

## Map

- **OpenStreetMap** data for Tema's Community 11 and 12: the roads, and the
  outlines of the buildings the town is built from. Map data © OpenStreetMap
  contributors.
  - Source: an export from https://www.openstreetmap.org (2026-11-13), in
    `sketch/maps/map.osm`
  - License: Open Database License (ODbL) 1.0
    (https://www.openstreetmap.org/copyright). The game says "© OpenStreetMap
    contributors" wherever it shows the map.
