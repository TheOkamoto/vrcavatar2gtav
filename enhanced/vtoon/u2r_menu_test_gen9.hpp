#pragma once
// M3 of research/paridade_legacy_enhanced_rc3.md: the radial menu of the Legacy inside the Enhanced host, TESTED WITHOUT A SCREEN.
// A text script drives the wheel the way the Legacy's autotest does (open it, pick a sector, go back, close it) and checks what must follow: the parameters the menu
// writes, the number of sectors the wheel shows, the labels (no internal name of the avatar, no empty sector), the whole tree of pages. The result goes to the log of
// the host as `menu test: PASS ...` / `menu test: FAIL ...` and a last line with the counts. The script is a file next to the plugin (VToonTrace_menu_test.txt), read when
// the game starts and only when VToonTrace.ini says `u2r_menu_test = 1`.
//
// The runner knows nothing of the game: it talks to a `Bridge` of functions, which the host fills with the real runtime and the real wheel and the test program
// (u2r_menu_test_gen9_test.cpp) fills with fakes.
//
//   # a comment                      blank lines are ignored
//   wait <millis>                    nothing for that long (the game keeps running)
//   open                             opens the wheel (the autotest way: the real keys are ignored while the script runs)
//   sector <n>                       activates sector n of the page that is open; -1 goes back (or closes the wheel on the first page)
//   puppet <0..1>                    turns the radial puppet that is open
//   close                            closes the wheel
//   set <parameter> <value>          sets a parameter of the animator (what a hand gesture or the menu would write: the staff of the Miltina fires with Ready 1 and GestureLeft 1)
//   expect <parameter> <value>       the parameter has this value (within 0.01)
//   wheel <text>                     the description of the wheel (`wheel=open mode=1 page=...`) contains the text
//   sectors <n>                      the page that is open shows n sectors
//   label <n> <text>                 sector n shows exactly this label
//   labels                           logs the label of every sector of the page that is open and fails on an empty one or an internal name
//   tree                             logs every page from the root and fails on an internal name or an empty label
//   log <text>                       a line in the log
//   done                             logs the counts and ends the script
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <functional>
#include <sstream>
#include <string>
#include <vector>

namespace vtoon_u2r_menu {

struct Bridge {
    std::function<float(const std::string&, float)> parameter;  // value of a parameter of the animator (the fallback when it does not exist)
    std::function<void(const std::string&, float)> setParameter;  // writes one (the verb `set`)
    std::function<void()> open;
    std::function<void(int)> sector;
    std::function<void(float)> puppet;
    std::function<void()> close;
    std::function<std::string()> wheelState;
    std::function<int()> sectorCount;
    std::function<std::string(int)> label;
    std::function<std::vector<std::string>()> tree;  // one text per control of every page, from the root: "<page> > <label> [<type>]"
    std::function<void(const std::string&)> log;
};

class MenuScript {
public:
    // false when the file is not there or holds no step
    bool LoadText(const std::string& text) {
        steps_.clear();
        std::istringstream lines(text);
        std::string line;
        while (std::getline(lines, line)) {
            while (!line.empty() && (line.back() == '\r' || line.back() == ' ' || line.back() == '\t')) line.pop_back();
            size_t start = 0;
            while (start < line.size() && (line[start] == ' ' || line[start] == '\t')) ++start;
            line.erase(0, start);
            if (line.empty() || line[0] == '#') continue;
            const size_t space = line.find(' ');
            Step step;
            step.verb = line.substr(0, space);
            if (space != std::string::npos) step.argument = line.substr(space + 1);
            steps_.push_back(std::move(step));
        }
        cursor_ = 0;
        finished_ = steps_.empty();
        waitUntil_ = 0;
        passed_ = failed_ = 0;
        return !steps_.empty();
    }

    bool LoadFile(const std::wstring& path) {
        std::ifstream stream(path, std::ios::binary);
        if (!stream) return false;
        std::ostringstream text;
        text << stream.rdbuf();
        return LoadText(text.str());
    }

    bool Active() const { return !finished_; }
    int Passed() const { return passed_; }
    int Failed() const { return failed_; }
    size_t StepCount() const { return steps_.size(); }

    // Runs every step that is due at `nowMillis`; a `wait` holds the next ones back
    void Tick(uint64_t nowMillis, const Bridge& bridge) {
        while (!finished_ && cursor_ < steps_.size() && nowMillis >= waitUntil_) {
            const Step& step = steps_[cursor_++];
            Run(step, nowMillis, bridge);
        }
        if (!finished_ && cursor_ >= steps_.size()) End(bridge);
    }

private:
    struct Step {
        std::string verb;
        std::string argument;
    };

    void Say(const Bridge& bridge, const std::string& text) const {
        if (bridge.log) bridge.log("menu test: " + text);
    }
    void Pass(const Bridge& bridge, const std::string& what) {
        ++passed_;
        Say(bridge, "PASS " + what);
    }
    void Fail(const Bridge& bridge, const std::string& what) {
        ++failed_;
        Say(bridge, "FAIL " + what);
    }
    void End(const Bridge& bridge) {
        finished_ = true;
        Say(bridge, "done: " + std::to_string(passed_) + " passed, " + std::to_string(failed_) + " failed, " + std::to_string(steps_.size()) + " steps");
    }

    static bool InternalName(const std::string& text) {
        return text.find("ExMenu") != std::string::npos || text.find("ExpressionsMenu") != std::string::npos || text.find("VRCExpressions") != std::string::npos;
    }

    void Run(const Step& step, uint64_t nowMillis, const Bridge& bridge) {
        const std::string& verb = step.verb;
        const std::string& argument = step.argument;
        if (verb == "wait") {
            waitUntil_ = nowMillis + static_cast<uint64_t>((std::max)(0L, std::strtol(argument.c_str(), nullptr, 10)));
        } else if (verb == "open") {
            if (bridge.open) bridge.open();
            Say(bridge, "open: " + (bridge.wheelState ? bridge.wheelState() : std::string()));
        } else if (verb == "sector") {
            const int index = static_cast<int>(std::strtol(argument.c_str(), nullptr, 10));
            if (bridge.sector) bridge.sector(index);
            Say(bridge, "sector " + std::to_string(index) + ": " + (bridge.wheelState ? bridge.wheelState() : std::string()));
        } else if (verb == "puppet") {
            if (bridge.puppet) bridge.puppet(static_cast<float>(std::strtod(argument.c_str(), nullptr)));
            Say(bridge, "puppet " + argument);
        } else if (verb == "close") {
            if (bridge.close) bridge.close();
            Say(bridge, "close: " + (bridge.wheelState ? bridge.wheelState() : std::string()));
        } else if (verb == "set") {
            const size_t space = argument.rfind(' ');
            if (space == std::string::npos || !bridge.setParameter) {
                Fail(bridge, "set needs `<parameter> <value>`: " + argument);
                return;
            }
            std::string name = argument.substr(0, space);
            while (!name.empty() && (name.back() == ' ' || name.back() == '\t')) name.pop_back();
            while (!name.empty() && (name.front() == ' ' || name.front() == '\t')) name.erase(name.begin());
            char* numberEnd = nullptr;
            const double parsed = std::strtod(argument.c_str() + space + 1, &numberEnd);
            if (name.empty() || numberEnd == argument.c_str() + space + 1 || *numberEnd != '\0' || !std::isfinite(parsed) || !std::isfinite(static_cast<float>(parsed))) {
                Fail(bridge, "set needs `<parameter> <number>`: " + argument);
                return;
            }
            const float missing = -1.0e9f;
            if (bridge.parameter && bridge.parameter(name, missing) == missing) {  // an avatar that is not loaded yet, or a name that is not one of its parameters: no ghost parameter
                Fail(bridge, "set: parameter " + name + " does not exist");
                return;
            }
            const float value = static_cast<float>(parsed);
            bridge.setParameter(name, value);
            Pass(bridge, name + " set to " + std::to_string(value));
        } else if (verb == "expect") {
            const size_t space = argument.rfind(' ');
            if (space == std::string::npos || !bridge.parameter) {
                Fail(bridge, "expect needs `<parameter> <value>`: " + argument);
                return;
            }
            const std::string name = argument.substr(0, space);
            const float wanted = static_cast<float>(std::strtod(argument.c_str() + space + 1, nullptr));
            const float missing = -1.0e9f;
            const float value = bridge.parameter(name, missing);
            if (value == missing) Fail(bridge, "parameter " + name + " does not exist");
            else if (std::fabs(value - wanted) <= 0.01f) Pass(bridge, name + " = " + std::to_string(value));
            else Fail(bridge, name + " is " + std::to_string(value) + ", expected " + std::to_string(wanted));
        } else if (verb == "wheel") {
            const std::string state = bridge.wheelState ? bridge.wheelState() : std::string();
            if (state.find(argument) != std::string::npos) Pass(bridge, "wheel has `" + argument + "`");
            else Fail(bridge, "wheel `" + state + "` has no `" + argument + "`");
        } else if (verb == "sectors") {
            const int wanted = static_cast<int>(std::strtol(argument.c_str(), nullptr, 10));
            const int count = bridge.sectorCount ? bridge.sectorCount() : -1;
            if (count == wanted) Pass(bridge, "sectors = " + std::to_string(count));
            else Fail(bridge, "sectors is " + std::to_string(count) + ", expected " + std::to_string(wanted));
        } else if (verb == "label") {
            const size_t space = argument.find(' ');
            const int index = static_cast<int>(std::strtol(argument.c_str(), nullptr, 10));
            const std::string wanted = space == std::string::npos ? std::string() : argument.substr(space + 1);
            const std::string shown = bridge.label ? bridge.label(index) : std::string();
            if (shown == wanted) Pass(bridge, "label " + std::to_string(index) + " = `" + shown + "`");
            else Fail(bridge, "label " + std::to_string(index) + " is `" + shown + "`, expected `" + wanted + "`");
        } else if (verb == "labels") {
            const int count = bridge.sectorCount ? bridge.sectorCount() : 0;
            bool clean = count > 0;
            for (int index = 0; index < count; ++index) {
                const std::string shown = bridge.label ? bridge.label(index) : std::string();
                Say(bridge, "label " + std::to_string(index) + ": `" + shown + "`");
                if (shown.empty()) {
                    clean = false;
                    Fail(bridge, "sector " + std::to_string(index) + " has no label");
                } else if (InternalName(shown)) {
                    clean = false;
                    Fail(bridge, "sector " + std::to_string(index) + " shows an internal name: " + shown);
                }
            }
            if (clean) Pass(bridge, "the " + std::to_string(count) + " sectors have a label and no internal name");
            else if (count == 0) Fail(bridge, "the page that is open shows no sector");
        } else if (verb == "tree") {
            const std::vector<std::string> rows = bridge.tree ? bridge.tree() : std::vector<std::string>();
            if (rows.empty()) {
                Fail(bridge, "the tree of pages is empty");
                return;
            }
            bool clean = true;
            for (const std::string& row : rows) {
                Say(bridge, "tree: " + row);
                if (InternalName(row)) {
                    clean = false;
                    Fail(bridge, "an internal name is shown: " + row);
                }
                if (row.find(" >  [") != std::string::npos) {  // "<page> > <label> [<type>]" with no label
                    clean = false;
                    Fail(bridge, "a sector has no label: " + row);
                }
            }
            if (clean) Pass(bridge, "the tree has " + std::to_string(rows.size()) + " controls, no internal name and no empty label");
        } else if (verb == "log") {
            Say(bridge, argument);
        } else if (verb == "done") {
            End(bridge);
            cursor_ = steps_.size();
        } else {
            Fail(bridge, "unknown step `" + verb + "`");
        }
    }

    std::vector<Step> steps_;
    size_t cursor_ = 0;
    uint64_t waitUntil_ = 0;
    bool finished_ = true;
    int passed_ = 0, failed_ = 0;
};

}  // namespace vtoon_u2r_menu
