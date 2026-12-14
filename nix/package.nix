{
  lib,
  buildHomeAssistantComponent,
}:
let
  manifest = lib.importJSON ../custom_components/window_advisor/manifest.json;
in
buildHomeAssistantComponent {
  owner = "pschmitt";
  domain = "window_advisor";
  inherit (manifest) version;

  src = lib.fileset.toSource {
    root = ../.;
    fileset = ../custom_components;
  };

  meta = {
    description = "Home Assistant custom component: Window Advisor";
    homepage = "https://github.com/pschmitt/homeassistant-window-advisor";
    changelog = "https://github.com/pschmitt/homeassistant-window-advisor/releases";
    license = lib.licenses.gpl3Only;
    platforms = lib.platforms.linux;
  };
}
