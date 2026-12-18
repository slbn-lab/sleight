.pragma library

// Each scale pairs the displayed setting with one change in a familiar scene.
function scale(label, combined, six) {
    switch (label) {
    case "placement":
        return ["bringing a pair of tracks into a room",
                ["0%", "stereo"], ["50%", "partway around you"], ["100%", "fully placed"]]
    case "azimuth":
        return ["hearing footsteps",
                ["−180°", "behind you"], ["−90°", "on your left"],
                ["0°", "straight ahead"], ["90°", "on your right"], ["180°", "behind you"]]
    case "elevation":
        return ["hearing a phone ring",
                ["−90°", "at your feet"], ["0°", "beside your ear"], ["90°", "over your head"]]
    case "distance":
        return ["talking to someone",
                ["1 m", "within arm’s reach"], ["3 m", "across a table"], ["6 m", "across a room"]]
    case "pan":
        return ["listening through earbuds",
                ["−100%", "left ear only"], ["0%", "both ears equally"], ["100%", "right ear only"]]
    case "balance":
        return ["turning down one speaker",
                ["−100%", "right muted"], ["0%", "both unchanged"], ["100%", "left muted"]]
    case "center":
        return ["a singer recorded equally on both sides",
                ["−24 db", "far behind the band"], ["0 db", "at the recorded level"], ["+6 db", "well out in front"]]
    case "sides":
        return ["two guitars playing different parts",
                ["−24 db", "almost together"], ["0 db", "as recorded"], ["+6 db", "differences stand out"]]
    case "bass focus":
        return ["bringing low notes toward the middle",
                ["off", "leave them where they are"], ["90 hz", "the deepest bass notes"], ["250 hz", "much of the bass line"]]
    case "low width":
    case "mid width":
    case "high width":
    case "width":
    case "final width":
        return [label==="low width" ? "low notes on two cellos" : label==="mid width" ? "a pair of guitars" :
                label==="high width" ? "cymbals on opposite sides" : "an orchestra across a stage",
                ["0%", "drawn together"], ["100%", "unchanged"], ["200%", "differences doubled"]]
    case "size":
    case "room size":
        return ["clapping your hands",
                ["2 m", "in a shower"], ["5 m", "in a bedroom"], ["10 m", "in an empty classroom"],
                ["25 m", "in a gymnasium"], ["50 m", "in a train station"]]
    case "reflection level":
    case "reflections":
        return ["hearing someone call your name",
                ["−25 db", "in an open field"], ["−12 db", "in a furnished room"], ["0 db", "in an empty room"],
                ["+10 db", "in a concrete stairwell"], ["+20 db", "in a tunnel"]]
    case "wall distance":
        return ["clapping near a wall",
                ["1 m", "within arm’s reach"], ["5 m", "across a bedroom"], ["25 m", "across a gym"]]
    case "wall softness":
        return six ? ["dropping your keys",
                      ["0%", "in a tiled bathroom"], ["25%", "in a brick hallway"],
                      ["50%", "in an unfurnished bedroom"], ["75%", "in a carpeted living room"],
                      ["100%", "in a closet full of clothes"]]
                   : ["dropping your keys",
                      ["0%", "in a tiled bathroom"], ["50%", "in an unfurnished bedroom"],
                      ["100%", "in a closet full of clothes"]]
    case "focus":
        return ["finding a ringing phone by ear",
                ["0%", "you know which side"], ["50%", "you know which corner"],
                ["100%", "you can point to the phone"]]
    case "3D width":
    case "source spread":
        return ["hearing two people talking",
                ["0°", "through one phone"], ["30°", "standing shoulder to shoulder"],
                ["60°", "across a dinner table"], ["120°", "on either side of your path"],
                ["180°", "one beside each ear"]]
    case "stereo width":
    case "widening":
        return ["hearing rain",
                ["0%", "on a window"], ["100%", "across a windshield"], ["200%", "all over the roof"]]
    case "low bypass":
        return ["sounds left out of the effect",
                ["off", "none"], ["100 hz", "a distant rumble"], ["500 hz", "a rumble and a low hum"],
                ["4,000 hz", "most of a conversation too"], ["20,000 hz", "even the hiss of a spray can"]]
    case "width order":
    case "widening order":
        return ["hearing friends sing in a room",
                ["0%", "the singers seem farther apart"], ["50%", "both singers and room spread out"],
                ["100%", "the whole room seems wider"]]
    case "breadth":
        return ["hearing applause",
                ["0%", "from one seat"], ["50%", "from a row"], ["100%", "from the whole audience"]]
    case "room":
        if (!combined)
            return ["hearing a group sing",
                    ["0%", "spread out in a field"], ["50%", "under a porch roof"],
                    ["100%", "inside a stairwell"]]
        // Combined room and room width both control reflection strength.
    case "room width":
        return ["hearing someone call your name",
                ["0%", "in an open field"], ["50%", "in a furnished room"], ["100%", "in an empty room"]]
    default:
        return [""]
    }
}
