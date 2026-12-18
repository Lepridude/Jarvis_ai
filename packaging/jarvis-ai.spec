Name: jarvis-ai
Version: 0.10.0
Release: 1
Summary: Russian desktop voice assistant with local and online chat
License: Apache-2.0
URL: https://github.com/Lepridude/Jarvis_ai
Source0: %{name}-%{version}.tar.gz
ExclusiveArch: x86_64
Requires: python3-gobject-base gobject-introspection at-spi2-core glib2 polkit
Requires: python3.13 python3.13-tkinter python-pip-wheel ca-certificates
Requires: espeak-ng xdg-utils playerctl fontconfig libatomic libdrm libxcb
Requires: libX11-xcb libxkbcommon-x11 libXi libXfixes libxkbfile libXtst
Requires: xcb-util-cursor xcb-util-wm xcb-util-keysyms xcb-util-image xcb-util-renderutil
Requires: libXcomposite libXdamage libXrandr mesa-libgbm libglvnd-glx libglvnd-egl
Requires: libwayland-client libwayland-cursor libwayland-egl nss alsa-lib pulseaudio-libs cups-libs
Recommends: xorg-x11-server-Xwayland
Recommends: geoclue2
Recommends: wireplumber
%global debug_package %{nil}
%global __brp_python_bytecompile %{nil}

%description
Russian assistant for Fedora Workstation and KDE Plasma. Downloads Qt and
local Russian and English speech models into a per-user environment after confirmation.

%prep
%setup -q

%build

%install
sh packaging/stage-linux.sh "%{buildroot}"
sed -i '1c#!/usr/bin/python3.13' "%{buildroot}/usr/lib/jarvis-ai/launcher.py"

%files
/usr/lib/jarvis-ai
/usr/bin/jarvis-ai
/usr/share/applications/jarvis-ai.desktop
/usr/share/icons/hicolor/scalable/apps/jarvis-ai.svg
/usr/share/doc/jarvis-ai

%changelog
* Fri Dec 18 2026 Lepridude <270723478+Lepridude@users.noreply.github.com> - 0.10.0-1
- Bilingual recognition, additional voices, web URLs and reviewed window controls

* Fri Dec 18 2026 Lepridude <270723478+Lepridude@users.noreply.github.com> - 0.9.0-1
- Voice interruption, desktop actions, auto model selection, local accounts and updates

* Thu Dec 17 2026 Lepridude <270723478+Lepridude@users.noreply.github.com> - 0.8.0-1
- Fedora desktop menu and reviewed Wayland actions with AT-SPI

* Thu Dec 17 2026 Lepridude <270723478+Lepridude@users.noreply.github.com> - 0.7.0-1
- Add browser commands, online search and per-site connection tests

* Thu Dec 17 2026 Lepridude <270723478+Lepridude@users.noreply.github.com> - 0.6.0-1
- Add local conversations, personal preferences and Telegram Desktop launcher

* Thu Dec 17 2026 Lepridude <270723478+Lepridude@users.noreply.github.com> - 0.5.0-1
- Add Russian neural speech and Ollama connection diagnostics

* Thu Dec 17 2026 Lepridude <270723478+Lepridude@users.noreply.github.com> - 0.4.0-1
- Initial Fedora package with a user-local Qt runtime and Wayland support
