# Run makepkg -si in the project root to build the checked-out sources.
pkgname=jarvis-ai
pkgver=0.7.0
pkgrel=1
pkgdesc='Русскоязычный голосовой помощник для CachyOS и Arch Linux'
arch=('x86_64')
url='https://github.com/Lepridude/Jarvis_ai'
license=('Apache-2.0')
depends=('python>=3.11' 'python-pip' 'tk' 'ca-certificates'
         'espeak-ng' 'xdg-utils' 'playerctl' 'fontconfig' 'libxkbcommon-x11'
         'libxcb' 'xcb-util-cursor' 'xcb-util-wm' 'xcb-util-keysyms' 'xcb-util-image'
         'xcb-util-renderutil' 'libxcomposite' 'libxdamage' 'libxrandr' 'libxtst'
         'libxi' 'libxfixes' 'libxkbfile' 'libglvnd' 'mesa' 'wayland' 'nss'
         'alsa-lib' 'libpulse' 'libcups' 'libdrm')
optdepends=('xorg-xwayland: окно первого запуска в Wayland' 'wireplumber: управление звуком через wpctl' 'geoclue: определение местоположения')

package() {
    cd "$startdir"
    sh packaging/stage-linux.sh "$pkgdir"
    install -Dm644 LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
