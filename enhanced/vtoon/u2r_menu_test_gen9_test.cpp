// Offline test of the menu script runner (u2r_menu_test_gen9.hpp): the steps, the waiting, the checks and their messages, with a fake wheel.
#include <cstdio>
#include <map>
#include <string>
#include <vector>

#include "u2r_menu_test_gen9.hpp"

namespace {
int failureCount = 0;
void Expect(bool condition, const char* what) {
    if (!condition) {
        std::printf("FAIL %s\n", what);
        ++failureCount;
    }
}
bool Contains(const std::vector<std::string>& lines, const std::string& part) {
    for (const std::string& line : lines) if (line.find(part) != std::string::npos) return true;
    return false;
}

struct FakeWheel {
    std::map<std::string, float> parameters{{"HairSwitch", 0.0f}, {"Smile", 0.0f}, {"Ready", 0.0f}, {"GestureLeft", 0.0f}, {"Magic", 0.0f}};
    bool isOpen = false;
    int opened = 0, closed = 0, selected = -2;
    float puppetValue = -1.0f;
    std::vector<std::string> pages{"Main > Hair [toggle]", "Main > Clothes [sub_menu]", "Clothes > Jacket [toggle]"};
    std::vector<std::string> log;

    vtoon_u2r_menu::Bridge Make() {
        vtoon_u2r_menu::Bridge bridge;
        bridge.parameter = [this](const std::string& name, float fallback) { auto found = parameters.find(name); return found == parameters.end() ? fallback : found->second; };
        bridge.open = [this]() { isOpen = true; ++opened; };
        bridge.sector = [this](int index) { selected = index; if (index == 0) parameters["HairSwitch"] = parameters["HairSwitch"] > 0.5f ? 0.0f : 1.0f; };
        bridge.puppet = [this](float value) { puppetValue = value; };
        bridge.setParameter = [this](const std::string& name, float value) { parameters[name] = value; };
        bridge.close = [this]() { isOpen = false; ++closed; };
        bridge.wheelState = [this]() { return isOpen ? std::string("wheel=open mode=1 page=Main sector=0 depth=1") : std::string("wheel=closed"); };
        bridge.sectorCount = []() { return 2; };
        bridge.label = [](int index) { return index == 0 ? std::string("Hair") : std::string("Clothes"); };
        bridge.tree = [this]() { return pages; };
        bridge.log = [this](const std::string& text) { log.push_back(text); };
        return bridge;
    }
};
}  // namespace

int main() {
    // 1. a good script: every check passes and the counts are said
    {
        FakeWheel wheel;
        const auto bridge = wheel.Make();
        vtoon_u2r_menu::MenuScript script;
        Expect(script.LoadText("# the hair\nopen\nwheel mode=1\nsectors 2\nlabel 0 Hair\nlabel 1 Clothes\ntree\nsector 0\nexpect HairSwitch 1\nsector 0\nexpect HairSwitch 0\nclose\nwheel closed\ndone\n"), "a script loads");
        Expect(script.Active(), "the script is active after it loads");
        script.Tick(1000, bridge);
        Expect(!script.Active(), "a script with no wait runs all in one tick and ends");
        Expect(script.Failed() == 0, "a good script fails nothing");
        Expect(script.Passed() == 8, "the eight checks of the good script passed");
        Expect(wheel.opened == 1 && wheel.closed == 1, "the wheel was opened and closed once");
        Expect(Contains(wheel.log, "menu test: done: 8 passed, 0 failed"), "the counts are said");
        Expect(Contains(wheel.log, "tree: Main > Hair [toggle]"), "the tree is logged row by row");
    }
    // 2. a wait holds the next steps back until its time
    {
        FakeWheel wheel;
        const auto bridge = wheel.Make();
        vtoon_u2r_menu::MenuScript script;
        script.LoadText("open\nwait 500\nsector 0\nexpect HairSwitch 1\n");
        script.Tick(1000, bridge);
        Expect(wheel.opened == 1 && wheel.selected == -2, "the step after a wait does not run at once");
        script.Tick(1400, bridge);
        Expect(wheel.selected == -2 && script.Active(), "nor before the wait is over");
        script.Tick(1500, bridge);
        Expect(wheel.selected == 0 && !script.Active() && script.Passed() == 1, "it runs when the wait is over and the script ends with the last step");
    }
    // 3. wrong results are failures with the values in the message
    {
        FakeWheel wheel;
        const auto bridge = wheel.Make();
        vtoon_u2r_menu::MenuScript script;
        script.LoadText("expect HairSwitch 1\nexpect Missing 0\nsectors 3\nlabel 0 Face\nwheel nothing\nrubbish 1\nexpect OnlyName\n");
        script.Tick(0, bridge);
        Expect(script.Failed() == 7, "seven wrong steps are seven failures");
        Expect(Contains(wheel.log, "FAIL HairSwitch is 0.000000, expected 1.000000"), "a parameter failure says both values");
        Expect(Contains(wheel.log, "FAIL parameter Missing does not exist"), "a missing parameter is said");
        Expect(Contains(wheel.log, "FAIL sectors is 2, expected 3"), "a sector count failure says both numbers");
        Expect(Contains(wheel.log, "FAIL label 0 is `Hair`, expected `Face`"), "a label failure says both labels");
        Expect(Contains(wheel.log, "FAIL unknown step `rubbish`"), "an unknown step is a failure");
    }
    // 3b. `set` writes a parameter (what a hand gesture or the menu would write) and `expect` reads it back; a bad `set` is a failure
    {
        FakeWheel wheel;
        const auto bridge = wheel.Make();
        vtoon_u2r_menu::MenuScript script;
        script.LoadText("set Ready 1\nexpect Ready 1\nset GestureLeft 7\nexpect GestureLeft 7\nset Magic 0.5\nexpect Magic 0.5\n");
        script.Tick(0, bridge);
        Expect(script.Passed() == 6 && script.Failed() == 0, "set then expect: six steps, all pass");
        Expect(Contains(wheel.log, "Ready set to 1.000000"), "a set says what it wrote");
        FakeWheel strange;
        const auto strangeBridge = strange.Make();
        vtoon_u2r_menu::MenuScript bad;
        bad.LoadText("set OnlyName\n");
        bad.Tick(0, strangeBridge);
        Expect(bad.Failed() == 1 && Contains(strange.log, "FAIL set needs"), "a set without a value is a failure");
        FakeWheel bare;
        auto bareBridge = bare.Make();
        bareBridge.setParameter = nullptr;
        vtoon_u2r_menu::MenuScript noWriter;
        noWriter.LoadText("set Ready 1\n");
        noWriter.Tick(0, bareBridge);
        Expect(noWriter.Failed() == 1, "without a writer the set is a failure, not a crash");
        FakeWheel refuse;
        const auto refuseBridge = refuse.Make();
        vtoon_u2r_menu::MenuScript refused;
        refused.LoadText("set Ghost 1\nset Ready abc\nset Ready 1e300\nset Ready nan\nset Ready 1x\n");
        refused.Tick(0, refuseBridge);
        Expect(refused.Failed() == 5 && refused.Passed() == 0, "an unknown parameter, text, a number too big for a float, nan and a tail after the number are five failures");
        Expect(refuse.parameters.count("Ghost") == 0 && refuse.parameters["Ready"] == 0.0f, "a refused set writes nothing (no ghost parameter)");
    }
    // 4. the tree check refuses an internal name and an empty label
    {
        FakeWheel wheel;
        wheel.pages = {"Main > ExMenu_Sinano [sub_menu]", "Main >  [toggle]", "Main > Face [sub_menu]"};
        const auto bridge = wheel.Make();
        vtoon_u2r_menu::MenuScript script;
        script.LoadText("tree\n");
        script.Tick(0, bridge);
        Expect(script.Failed() == 2, "an internal name and an empty label are two failures");
        Expect(Contains(wheel.log, "FAIL an internal name is shown"), "the internal name is named");
        Expect(Contains(wheel.log, "FAIL a sector has no label"), "the empty label is named");
        wheel.pages.clear();
        vtoon_u2r_menu::MenuScript empty;
        empty.LoadText("tree\n");
        empty.Tick(0, bridge);
        Expect(empty.Failed() == 1, "an empty tree is a failure");
    }
    // 4b. the labels of the page that is open
    {
        FakeWheel wheel;
        const auto bridge = wheel.Make();
        vtoon_u2r_menu::MenuScript script;
        script.LoadText("labels\n");
        script.Tick(0, bridge);
        Expect(script.Passed() == 1 && script.Failed() == 0, "two labels with a name pass");
        Expect(Contains(wheel.log, "label 0: `Hair`") && Contains(wheel.log, "label 1: `Clothes`"), "every label is logged");
        auto empty = wheel.Make();
        empty.label = [](int index) { return index == 0 ? std::string("Hair") : std::string(); };
        vtoon_u2r_menu::MenuScript second;
        second.LoadText("labels\n");
        second.Tick(0, empty);
        Expect(second.Failed() == 1 && Contains(wheel.log, "FAIL sector 1 has no label"), "an empty label is named");
        auto internal = wheel.Make();
        internal.label = [](int) { return std::string("ExMenu_Shinano"); };
        vtoon_u2r_menu::MenuScript third;
        third.LoadText("labels\n");
        third.Tick(0, internal);
        Expect(third.Failed() == 2 && Contains(wheel.log, "shows an internal name"), "an internal name is named for each sector");
    }
    // 5. nothing to run
    {
        vtoon_u2r_menu::MenuScript script;
        Expect(!script.LoadText("# only a comment\n\n"), "a script with no step does not load");
        Expect(!script.Active(), "and it is not active");
        Expect(!script.LoadFile(L"does_not_exist.txt"), "a file that is not there does not load");
    }
    std::printf("%s (%d failures)\n", failureCount ? "FAILED" : "OK: menu script", failureCount);
    return failureCount ? 2 : 0;
}
