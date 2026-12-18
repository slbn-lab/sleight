pragma Singleton
import QtQuick
import QtCore
import "Folds.js" as Folds

QtObject {
    // vinylseek sleeve inks at f28cdf4. Order: ground, text, muted,
    // selected, stock, fold and accent. Scene roles are derived below.
    readonly property var palettes: ({
        "seasalt": ['#13171b', '#dedfdc', '#a6acae', '#f0efea', '#536877', '#708391', '#9ab5bd'],
        "ribbon compote": ['#1b151c', '#e1d5d9', '#b6a3ae', '#f6e7e8', '#725970', '#94788e', '#c6acae'],
        "black cherry": ['#110e18', '#f1dfea', '#a2adc9', '#9aafcb', '#422033', '#96475e', '#ffc074'],
        "night honey": ['#101329', '#ece6fd', '#c8bdeb', '#ffc765', '#4a2844', '#734965', '#ff9c46'],
        "lime pickle": ['#282519', '#e8eac8', '#d0c79e', '#cce678', '#40301f', '#6c8d48', '#f79986'],
        "copper kettle": ['#0b1622', '#e3eaf3', '#a3b9d9', '#e99c69', '#352639', '#72535d', '#9cbbef'],
        "mustard seed": ['#361f10', '#fff0c8', '#e6c893', '#f8cc4e', '#492637', '#9c7632', '#9dcfff'],
        "paprika": ['#180c13', '#ffe4bb', '#f6b89a', '#f9895f', '#450f19', '#aa633c', '#a5cdff'],
        "mint chocolate": ['#311c24', '#f7dcc9', '#c8b5b1', '#aeeac2', '#57332e', '#876252', '#ffa483'],
        "blue corn": ['#232e47', '#ffe6bf', '#c4cbf1', '#9cb9e9', '#182543', '#8e7f62', '#ffa36c'],
        "beetroot": ['#200720', '#fdd5ed', '#e3a2d1', '#e996b6', '#46102c', '#9c4a7c', '#c0fa5b'],
        "ube": ['#241728', '#f7dfff', '#d9b6d0', '#b3acd1', '#352044', '#7868b2', '#f3bf77'],
        "black sesame": ['#060709', '#e5e2d6', '#bdbbb1', '#fffdf0', '#45413d', '#66635a', '#ff6046']
    })
    // Local files are shared by the standalone window and the embedded trial.
    readonly property FontLoader sans: FontLoader { source: "fonts/RadioCanada.ttf" }
    readonly property FontLoader serif: FontLoader { source: "fonts/AndadaPro.ttf" }
    readonly property FontLoader mono: FontLoader { source: "fonts/SometypeMono.ttf" }

    // Carry the same subjects between the field, setup and guide.
    readonly property color placementInk: mix("#a8cddd", text, .16)
    readonly property color roomInk: mix("#e8b57e", text, .16)
    readonly property color listeningInk: mix("#b0d79b", text, .16)
    readonly property color widthInk: mix("#c7abea", text, .16)
    readonly property color inputInk: mix("#82d9cc", text, .16)
    readonly property color displayInk: mix("#eda7b3", text, .16)

    // Let the audio model determine the order and the interpolation interval.
    readonly property var materialInks: ({
        glass: "#80d5e4", brick: "#fa996e", drywall: "#e6d8b6",
        curtains: "#bda2f6", drapes: "#f48aae"
    })
    function materialInk(materials, softness) {
        const position = softness * (materials.length-1)
        const lower = Math.floor(position)
        const a = materialInks[materials[lower]] || selected
        const b = materialInks[materials[Math.ceil(position)]] || selected
        return mix(mix(a, b, position-lower), text, .12)
    }

    // The soundmap's shape is chosen apart from its inks. Folds.js holds the folded ones.
    readonly property var shapes: Folds.names
    readonly property var textures: ["dye", "selvedge", "stock"]
    readonly property var finishes: ["solid", "retraced", "hairline"]
    readonly property bool trial: Qt.application.organization === "sleight-trial"
    property Settings settings: Settings {
        property string colourway: trial ? "seasalt" : "black cherry"
        property string shape: "pocket"
        property string texture: "dye"
        property string finish: trial ? "retraced" : "solid"
    }
    readonly property string texture: textures.includes(settings.texture) ? settings.texture : "dye"
    readonly property string finish: finishes.includes(settings.finish) ? settings.finish : "solid"
    readonly property bool pencil: finish !== "solid"
    readonly property string shape: shapes.indexOf(settings.shape) < 0 ? "pocket" : settings.shape
    readonly property string name: palettes[settings.colourway] ? settings.colourway : "black cherry"
    readonly property var inks: palettes[name]
    readonly property color page: inks[0]
    readonly property color text: inks[1]
    readonly property color quiet: inks[2]
    readonly property color selected: inks[3]
    readonly property color stock: inks[4]
    readonly property color fold: inks[5]
    readonly property color accent: inks[6]
    readonly property color recordLight: mix(text, "#ff515a", .68)
    readonly property color recordWarm: mix(light, "#ff8870", .54)
    readonly property color track: mix(page, quiet, .35)
    readonly property color floorInk: pencil ? mix(text, selected, .29) : mix(page, stock, .85)
    readonly property color graphite: mix("#030109", page, .67)
    readonly property color direct: pencil ? mix(accent, "#670702", .56) : accent
    readonly property color reflected: pencil ? mix(selected, stock, .64) : selected
    readonly property color wall: mix(fold, selected, .43)
    readonly property color light: "#fff8ee"
    // Paper planes of the folded soundmaps, from the brightest edge to the deepest turn.
    readonly property var paper: ({
        "soft": mix(selected, wall, pencil ? .4 : .57),
        "mauve": mix(wall, stock, .25),
        "rose": mix(fold, wall, .52),
        "mid": mix(wall, stock, .56),
        "fold": fold,
        "shadow": mix(fold, stock, .52)
    })
    function mix(a: color, b: color, f: real): color {
        return Qt.rgba(a.r+(b.r-a.r)*f, a.g+(b.g-a.g)*f, a.b+(b.b-a.b)*f, 1)
    }
}
