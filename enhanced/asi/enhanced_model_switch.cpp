// EnhancedModelSwitch.asi - one automatic ped switch per ASI load.
// GTA V Enhanced, x64. Resolve ScriptHookV dynamically, with no SDK or game files.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <cwchar>
#include <type_traits>

namespace {
// Unknown native hashes can terminate the game. Keep this list closed.
enum class Native : uint64_t {
    PlayerId          = 0x4F8644AF03D0E0D6ull,
    PlayerPedId       = 0xD80958FC74E988A6ull,
    SetPlayerModel    = 0x00A1CADD00108836ull,
    RequestModel      = 0x963D27A58DF860ACull,
    HasModelLoaded    = 0x98A4EB5D89A0C952ull,
    ReleaseModel      = 0xE532F5D78798DAABull,
    DefaultComponents = 0x45EEE61580806D63ull,
    // Same hashes the Legacy autotest calls on this game build (vtoon_autotest.hpp).
    SetEntityCoords   = 0x06843DA7060A026Bull,
    SetEntityHeading  = 0x8E2530AA8ADA980Eull,
    CollisionAtCoord  = 0x07503F7948F491A7ull,
    SetClockTime      = 0x47C3B5848C3E45D8ull,
    FreezePosition    = 0x428CA6DBD1094446ull,
    SetInvincible     = 0x3882114BDE571AD4ull,  // SET_ENTITY_INVINCIBLE: Martin's men hunt the player in Los Santos in this save
    CreateCamParams   = 0xB51194800B257161ull,
    SetCamActive      = 0x026FB97D0A425F84ull,
    RenderScriptCams  = 0x07E5B515DB0636FCull,
    PointCamAtCoord   = 0xF75497BB865F0803ull,
    DestroyCam        = 0x865908C81A2C22E9ull,
    SetWantedLevel    = 0x39FF19C64EF7DA5Bull,
    SetMaxWanted      = 0xAA5F02DB48D704B9ull,
    ClearWanted       = 0xB302540597885499ull,  // CLEAR_PLAYER_WANTED_LEVEL
    DispatchCops      = 0xDB172424876553F4ull,  // SET_DISPATCH_COPS_FOR_PLAYER
    RandomCops        = 0x102E68B2024D536Dull,  // SET_CREATE_RANDOM_COPS
    PoliceIgnore      = 0x32C62AA929C2DA6Aull,
    DisplayHud        = 0xA6294919E56FF02Aull,
    DisplayRadar      = 0xA0EBB943C300E693ull,
    TerminateScripts  = 0x9DC711BC69C548DFull,  // TERMINATE_ALL_SCRIPTS_WITH_THIS_NAME, as the Legacy autotest does for the phone
    GetEntityCoords   = 0x3FEF770D40960D5Aull,  // result: three 64-bit slots, a float in the low half of each
    HideHudComponent  = 0x6806C51AD12B83B8ull,  // HIDE_HUD_COMPONENT_THIS_FRAME
    LoadingScreen     = 0x10D0A8F259E93EC9ull,  // IS_LOADING_SCREEN_ACTIVE
    SwitchInProgress  = 0xD9D2CFFF49FAB35Full,  // IS_PLAYER_SWITCH_IN_PROGRESS
    EntityExists      = 0x7239B21A38F536BAull,  // DOES_ENTITY_EXIST
    // The label of the photo being taken: the same seven calls, with the same hashes, as the Legacy autotest (u2r_animator_autotest.hpp).
    SetTextFont       = 0x66E0276CC5F6B9DAull,
    SetTextScale      = 0x07C837F9A01C34C9ull,
    SetTextColour     = 0xBE6B23FFA53FB442ull,
    SetTextOutline    = 0x2513DFB0FB8400FEull,
    BeginTextDisplay  = 0x25FBB336DF1804CBull,  // BEGIN_TEXT_COMMAND_DISPLAY_TEXT
    AddTextPlayerName = 0x6C188BE134E074AAull,  // ADD_TEXT_COMPONENT_SUBSTRING_PLAYER_NAME: puts the string itself in the text
    EndTextDisplay    = 0xCD015E5BB0D96A57ull,  // END_TEXT_COMMAND_DISPLAY_TEXT
    // Running shots, the same four natives with the same hashes as the Legacy autotest (u2r_animator_autotest.hpp: `move = run`, `follow = 1`).
    GoStraightToCoord = 0xD76B57B44F1E6F8Bull,  // TASK_GO_STRAIGHT_TO_COORD
    ClearPedTasks     = 0xE1EF3C1216AFF2CDull,  // CLEAR_PED_TASKS
    AttachCamToEntity = 0xFEDB7D269E8C60E3ull,
    PointCamAtEntity  = 0x5640BFF86B16E8DCull,
    // Martin Madrazo's men hunt the player in Los Santos in this save and walk into the frames (the Legacy test save is another one, it has no
    // such natives). DELETE_PED has the hash of the Legacy autotest (u2r_autotest_actors.hpp); the other three are the documented ones, checked by the log.
    DeletePed         = 0x9614299DCB53E54Bull,
    SetAsMissionEntity = 0xAD738C3085FE7E11ull,  // SET_ENTITY_AS_MISSION_ENTITY
    RelationshipBetweenPeds = 0xEBA5AD3A0EAF7121ull,  // GET_RELATIONSHIP_BETWEEN_PEDS
    EntityModel       = 0x9F47B058362C84B5ull,  // GET_ENTITY_MODEL
    VehiclePedIsIn    = 0x9A9112A0FE9A4713ull,  // GET_VEHICLE_PED_IS_IN: with the second argument true, the last vehicle even when the ped got out of it
    DeleteVehicle     = 0xEA386986E786A54Full,
};

struct ShvApi {
    void (*scriptRegister)(HMODULE, void (*)());
    void (*scriptUnregister)(HMODULE);
    void (*scriptWait)(DWORD);
    void (*nativeInit)(uint64_t);
    void (*nativePush64)(uint64_t);
    uint64_t* (*nativeCall)();
    int (*worldGetAllPeds)(int*, int);  // the handles of the peds of the world; optional (the test still runs without it)

    bool Bind() {
        HMODULE dll = GetModuleHandleW(L"ScriptHookV.dll");
        if (!dll) return false;
        auto bind = [dll](auto& fn, const char* decorated, const char* plain) {
            auto proc = GetProcAddress(dll, decorated);
            if (!proc) proc = GetProcAddress(dll, plain);
            fn = reinterpret_cast<std::remove_reference_t<decltype(fn)>>(proc);
        };
        bind(scriptRegister, "?scriptRegister@@YAXPEAUHINSTANCE__@@P6AXXZ@Z", "scriptRegister");
        bind(scriptUnregister, "?scriptUnregister@@YAXPEAUHINSTANCE__@@@Z", "scriptUnregister");
        bind(scriptWait, "?scriptWait@@YAXK@Z", "scriptWait");
        bind(nativeInit, "?nativeInit@@YAX_K@Z", "nativeInit");
        bind(nativePush64, "?nativePush64@@YAX_K@Z", "nativePush64");
        bind(nativeCall, "?nativeCall@@YAPEA_KXZ", "nativeCall");
        bind(worldGetAllPeds, "?worldGetAllPeds@@YAHPEAHH@Z", "worldGetAllPeds");
        return scriptRegister && scriptWait && nativeInit && nativePush64 && nativeCall;
    }
};

ShvApi shv{};
bool registered = false;
bool started = false;
wchar_t iniPath[MAX_PATH], logPath[MAX_PATH];

bool SetPaths(HMODULE self) {
    DWORD len = GetModuleFileNameW(self, iniPath, MAX_PATH);
    if (!len || len >= MAX_PATH) return false;
    wchar_t* slash = wcsrchr(iniPath, L'\\');
    if (!slash) return false;
    slash[1] = 0;
    if (wcslen(iniPath) + _countof(L"EnhancedModelSwitch.ini") > MAX_PATH) return false;
    wcscpy_s(logPath, iniPath);
    wcscat_s(logPath, L"EnhancedModelSwitch.log");
    wcscat_s(iniPath, L"EnhancedModelSwitch.ini");
    return true;
}

template<class... Args>
void Log(const char* format, Args... args) {
    FILE* file = nullptr;
    if (_wfopen_s(&file, logPath, L"a") != 0) return;
    SYSTEMTIME t;
    GetLocalTime(&t);
    fprintf(file, "[%04d-%02d-%02d %02d:%02d:%02d.%03d] ",
            t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, t.wMilliseconds);
    fprintf(file, format, args...);
    fputc('\n', file);
    fclose(file);
}

constexpr uint32_t JoaatLower(const wchar_t* name) {
    uint32_t h = 0;
    for (; *name; ++name) {
        wchar_t c = *name;
        if (c > 127) return 0;
        h += (c >= 'A' && c <= 'Z') ? c + ('a' - 'A') : c;
        h += h << 10;
        h ^= h >> 6;
    }
    h += h << 3;
    h ^= h >> 11;
    return h + (h << 15);
}
static_assert(JoaatLower(L"PLAYER_TWO") == 0x9B810FA2u);

// Trim inline INI comments as well as whitespace. Reject truncated values.
template<size_t N>
bool ReadValue(const wchar_t* key, wchar_t (&value)[N]) {
    if (GetPrivateProfileStringW(L"switch", key, L"", value, N, iniPath) == N - 1)
        return false;
    value[wcscspn(value, L";")] = 0;
    const wchar_t* first = value + wcsspn(value, L" \t");
    size_t n = wcslen(first);
    while (n && (first[n - 1] == L' ' || first[n - 1] == L'\t')) --n;
    wmemmove(value, first, n);
    value[n] = 0;
    return true;
}

bool ParseNumber(const wchar_t* s, int base, uint32_t& result) {
    if (!*s || *s == L'-' || *s == L'+') return false;
    wchar_t* end;
    auto number = wcstoull(s, &end, base);
    if (*end || number > UINT32_MAX) return false;
    result = static_cast<uint32_t>(number);
    return true;
}

// Native arguments are 64-bit slots: a float travels as its 32 bits in the low half, a string as a pointer.
inline uint64_t Slot(float value) { uint32_t bits; std::memcpy(&bits, &value, 4); return bits; }
inline uint64_t Slot(bool value) { return value ? 1 : 0; }
inline uint64_t Slot(int value) { return static_cast<uint64_t>(static_cast<int64_t>(value)); }
inline uint64_t Slot(uint32_t value) { return value; }
inline uint64_t Slot(const char* value) { return reinterpret_cast<uint64_t>(value); }
inline uint64_t Slot(int* value) { return reinterpret_cast<uint64_t>(value); }  // DELETE_PED takes the address of the handle

template<class... Args>
uint64_t* Call(Native id, Args... args) {
    shv.nativeInit(static_cast<uint64_t>(id));
    (shv.nativePush64(Slot(args)), ...);
    return shv.nativeCall();
}

// The photo being taken, top left, so a screenshot or a video frame says which model and which scene it shows (the Legacy autotest does the same).
// The text lives in static storage: the native keeps the pointer until the frame is drawn. It sits below the top-left block of the screen, where
// the overlay of the capture tools prints its numbers and the game shows its subtitle and help boxes (a label there is printed over them).
char shotLabel[128] = {};
char modelName[48] = {};
int modelIndex = 0, modelCount = 0;

void DrawLabel() {
    if (!shotLabel[0]) return;
    Call(Native::SetTextFont, 0);
    Call(Native::SetTextScale, 0.0f, 0.45f);
    Call(Native::SetTextColour, 255, 235, 90, 255);
    Call(Native::SetTextOutline);
    Call(Native::BeginTextDisplay, "STRING");
    Call(Native::AddTextPlayerName, shotLabel);
    Call(Native::EndTextDisplay, 0.012f, 0.19f, 0);
}

// The three protagonists say who they are next to the model name.
const char* CharacterOf(const char* name) {
    // the model names are case-insensitive (JoaatLower), so is this
    if (!_stricmp(name, "player_zero")) return " (Michael)";
    if (!_stricmp(name, "player_one")) return " (Franklin)";
    if (!_stricmp(name, "player_two")) return " (Trevor)";
    return "";
}

void SetModelForLabel(int index, int count, const wchar_t* name) {
    modelIndex = index;
    modelCount = count;
    size_t length = 0;
    for (; name[length] && length + 1 < sizeof(modelName); ++length) modelName[length] = name[length] < 128 ? static_cast<char>(name[length]) : '_';
    modelName[length] = 0;
}

// Test sessions run with the police off from start to finish: the airport is restricted and a wanted level breaks the scenes.
// The enemies of the player (Martin Madrazo's men hunt Michael and Trevor in this save: the red dots of the map) walk into the frames and into the run.
// Every half second the peds of the world are listed and the ones that dislike or hate the player are deleted, wherever they are; the other peds stay.
void ClearHunters() {
    static ULONGLONG next = 0, report = 0;
    static int removed = 0;
    if (!shv.worldGetAllPeds || GetTickCount64() < next) return;
    next = GetTickCount64() + 500;
    auto me = Call(Native::PlayerPedId);
    const int player = me ? static_cast<int>(*me) : 0;
    int peds[256];
    const int count = (std::min)(shv.worldGetAllPeds(peds, 256), 256);  // parentheses: windows.h defines a min macro
    int hostile = 0;
    auto mine = Call(Native::VehiclePedIsIn, player, false);
    const int playerVehicle = mine ? static_cast<int>(*mine) : 0;  // never the car the player sits in
    for (int index = 0; index < count; ++index) {
        int handle = peds[index];
        if (!handle || handle == player) continue;
        auto relation = Call(Native::RelationshipBetweenPeds, handle, player);
        const int feeling = relation ? static_cast<int>(*relation) : 255;  // 0 companion, 1 respect, 2 like, 3 neutral, 4 dislike, 5 hate
        if (feeling != 4 && feeling != 5) continue;
        ++hostile;
        auto model = Call(Native::EntityModel, handle);
        const uint32_t modelHash = model ? static_cast<uint32_t>(*model) : 0;
        // Their car goes too (the one they sit in or the one they got out of), else it stays on the road with its doors open.
        auto theirs = Call(Native::VehiclePedIsIn, handle, true);
        int vehicle = theirs ? static_cast<int>(*theirs) : 0;
        const bool car = vehicle && vehicle != playerVehicle;
        if (car) {
            Call(Native::SetAsMissionEntity, vehicle, true, true);
            Call(Native::DeleteVehicle, &vehicle);
        }
        Call(Native::SetAsMissionEntity, handle, true, true);  // a ped of a story script is deleted only by whoever owns it
        Call(Native::DeletePed, &handle);
        if (removed++ < 16) Log("Hostile ped removed: model 0x%08X, feeling toward the player %d%s", modelHash, feeling, car ? ", its vehicle too" : "");
    }
    if (GetTickCount64() >= report) {
        report = GetTickCount64() + 5000;
        Log("Peds of the world %d, hostile %d, removed so far %d", count, hostile, removed);
    }
}
void PoliceOff() {
    ClearHunters();
    auto who = Call(Native::PlayerId);
    const uint32_t player = who ? static_cast<uint32_t>(*who) : 0;
    Call(Native::SetMaxWanted, 0);
    Call(Native::ClearWanted, player);
    Call(Native::PoliceIgnore, player, true);
    Call(Native::DispatchCops, player, false);
    Call(Native::RandomCops, false);
}

// Script wait that keeps the police off on every frame it yields.
void Wait(DWORD ms) {
    const ULONGLONG until = GetTickCount64() + ms;
    do {
        PoliceOff();
        DrawLabel();
        shv.scriptWait(0);
    } while (GetTickCount64() < until);
}

bool WaitForModel(uint32_t hash) {
    const ULONGLONG start = GetTickCount64();
    Log("HAS_MODEL_LOADED polling (10000 ms timeout)");
    while (GetTickCount64() - start < 10000) {
        auto result = Call(Native::HasModelLoaded, hash);
        if (!result) {
            Log("Failed: no HAS_MODEL_LOADED result");
            return false;
        }
        if (static_cast<uint32_t>(*result)) {
            Log("HAS_MODEL_LOADED true");
            return true;
        }
        Wait(0);
    }
    Log("Timeout: model 0x%08X did not load in 10000 ms", hash);
    return false;
}

struct Shot {
    float x, y, z, heading;
    bool face;
    bool distant;  // frame=far: a telephoto view from 100 m (`far` is a macro of windows.h)
    int gait;      // move = walk (1), run (2), sprint (3): the ped is not frozen and goes straight ahead, as in the Legacy autotest
    bool follow;   // follow = 1: the camera is attached to the ped and goes with it
    float azimuth; // where the camera stands around the ped, degrees, relative to the ped (0 in front, 90 at its right, 180 behind)
    int holdMs;    // wait_ms: how long this shot stays (the [scene] hold_ms when 0)
};

bool ReadShot(int index, Shot& shot) {
    wchar_t section[16], text[256], frame[16];
    swprintf_s(section, L"shot%d", index);
    if (!GetPrivateProfileStringW(section, L"place", L"", text, 256, iniPath)) return false;
    text[wcscspn(text, L";")] = 0;
    if (swscanf_s(text, L"%f , %f , %f , %f", &shot.x, &shot.y, &shot.z, &shot.heading) != 4) return false;
    GetPrivateProfileStringW(section, L"frame", L"body", frame, 16, iniPath);
    shot.face = wcsncmp(frame, L"face", 4) == 0;
    shot.distant = wcsncmp(frame, L"far", 3) == 0;
    wchar_t move[16];
    GetPrivateProfileStringW(section, L"move", L"", move, 16, iniPath);
    shot.gait = !_wcsnicmp(move, L"walk", 4) ? 1 : !_wcsnicmp(move, L"run", 3) ? 2 : !_wcsnicmp(move, L"sprint", 6) ? 3 : 0;
    shot.follow = GetPrivateProfileIntW(section, L"follow", 0, iniPath) != 0;
    shot.azimuth = static_cast<float>(GetPrivateProfileIntW(section, L"azimuth", 0, iniPath));
    shot.holdMs = GetPrivateProfileIntW(section, L"wait_ms", 0, iniPath);
    return true;
}

// Root position of the ped; false when the native gives nothing.
bool PedPosition(uint32_t ped, float (&out)[3]) {
    auto where = Call(Native::GetEntityCoords, ped, true);
    if (!where) return false;
    for (int axis = 0; axis < 3; ++axis) {
        const uint32_t bits = static_cast<uint32_t>(where[axis]);
        std::memcpy(&out[axis], &bits, 4);
    }
    return true;
}

// True when the ped already stands at the shot's place. Teleporting it there again makes it drop and hop.
bool StandsAt(uint32_t ped, const Shot& shot) {
    float at[3];
    return PedPosition(ped, at) && std::fabs(at[0] - shot.x) < 1.0f && std::fabs(at[1] - shot.y) < 1.0f && std::fabs(at[2] - shot.z) < 1.5f;
}

// Visit every [shotN] place with a front camera, like the Legacy autotest: same place list for every avatar.
void RunShots() {
    const int hour = GetPrivateProfileIntW(L"scene", L"hour", 13, iniPath);
    const int hold = GetPrivateProfileIntW(L"scene", L"hold_ms", 7000, iniPath);
    int cam = 0, shots = 0;
    uint32_t ped = 0;
    Shot shot;
    auto who = Call(Native::PlayerId);
    const uint32_t player = who ? static_cast<uint32_t>(*who) : 0;
    Call(Native::SetMaxWanted, 0);  // no police in the test scenes
    const bool keepInvincible = GetPrivateProfileIntW(L"switch", L"invincible", 1, iniPath) != 0;
    int total = 0;
    for (Shot probe; total < 16 && ReadShot(total + 1, probe);) ++total;
    for (int index = 1; index <= 16; ++index) {
        if (!ReadShot(index, shot)) {
            if (index == 1) Log("No usable [shot1] place in the ini: stopping");
            break;
        }
        Call(Native::SetWantedLevel, player, 0, false);
        Call(Native::TerminateScripts, "cellphone_controller");  // story phone calls talk over the photos
        Call(Native::DisplayRadar, false);  // no minimap in the frames
        Call(Native::DisplayHud, false);
        auto result = Call(Native::PlayerPedId);
        ped = result ? static_cast<uint32_t>(*result) : 0;
        if (!ped) { Log("Shot %d skipped: no ped", index); continue; }
        Log("Shot %d: place %.2f %.2f %.2f heading %.0f frame=%s", index, shot.x, shot.y, shot.z, shot.heading, shot.distant ? "far" : shot.face ? "face" : "body");
        snprintf(shotLabel, sizeof(shotLabel), "modelo %d/%d  %s%s  foto %d/%d  %s", modelIndex, modelCount, modelName, CharacterOf(modelName), index, total,
                 shot.distant ? "longe" : shot.gait ? (shot.gait == 1 ? "andando" : "correndo") : shot.face ? "rosto" : "corpo");
        const bool samePlace = StandsAt(ped, shot);
        // A ped frozen by the previous shot would hang in the air at a new place, and a ped that has to run must not be frozen at all: it would only
        // play the run animation in place, like on a treadmill.
        if (!samePlace || shot.gait) Call(Native::FreezePosition, ped, false);
        Call(Native::SetClockTime, hour, 0, 0);
        if (!samePlace)
            Call(Native::SetEntityCoords, ped, shot.x, shot.y, shot.z, false, false, false, true);  // the game adds the ped's standing height itself: the ini z is the ground
        Call(Native::SetEntityHeading, ped, shot.heading);
        Call(Native::CollisionAtCoord, shot.x, shot.y, shot.z);
        Call(Native::SetInvincible, ped, true);
        // Ask for the destination's collision every frame while the ped lands: after a far teleport the ground is not there yet and
        // the ped would hover. Freezing happens only after this.
        for (ULONGLONG until = GetTickCount64() + 5000; GetTickCount64() < until;) {
            Call(Native::CollisionAtCoord, shot.x, shot.y, shot.z);
            Wait(0);
        }
        // Right after SET_PLAYER_MODEL the game can put the new ped back where the old one stood: move it again.
        if (!samePlace && !StandsAt(ped, shot)) {
            Log("Shot %d: the first move did not stick, moving again", index);
            Call(Native::SetEntityCoords, ped, shot.x, shot.y, shot.z, false, false, false, true);
            Call(Native::SetEntityHeading, ped, shot.heading);
            for (ULONGLONG until = GetTickCount64() + 3000; GetTickCount64() < until;) {
                Call(Native::CollisionAtCoord, shot.x, shot.y, shot.z);
                Wait(0);
            }
        }
        float rootX = shot.x, rootY = shot.y, rootZ = shot.z;
        float at[3];
        if (PedPosition(ped, at)) {
            rootX = at[0];
            rootY = at[1];
            rootZ = at[2];
            Log("Shot %d: ped settled at %.2f %.2f %.2f%s", index, rootX, rootY, rootZ, samePlace ? " (already there)" : "");
        }
        if (!shot.gait) Call(Native::FreezePosition, ped, true);  // a running ped is not held in place
        const float radians = shot.heading * 0.0174533f;
        const float dist = shot.distant ? 100.0f : shot.face ? 0.95f : 2.4f, fov = shot.distant ? 6.0f : shot.face ? 35.0f : 40.0f;
        // The ini place is the standing height of the ped root; the head sits about 0.7 above it.
        const float aimZ = rootZ + (shot.distant ? 0.9f : shot.face ? 0.68f : 0.05f);
        if (cam) Call(Native::DestroyCam, cam, false);
        auto made = Call(Native::CreateCamParams, "DEFAULT_SCRIPTED_CAMERA", rootX - std::sin(radians) * dist,
                         rootY + std::cos(radians) * dist, aimZ + (shot.face ? 0.0f : 0.15f), 0.0f, 0.0f, 0.0f, fov, true, 2);
        cam = made ? static_cast<int>(*made) : 0;
        if (shot.follow) {  // as the Legacy autotest: attached to the ped at an angle around it, pointing at it
            const float around = shot.azimuth * 0.0174533f;
            Call(Native::AttachCamToEntity, cam, ped, std::sin(around) * dist, std::cos(around) * dist, 0.19f + (aimZ - rootZ), true);
            Call(Native::PointCamAtEntity, cam, ped, 0.0f, 0.0f, 0.05f + (aimZ - rootZ), true);
        } else {
            Call(Native::PointCamAtCoord, cam, rootX, rootY, aimZ);
        }
        Call(Native::SetCamActive, cam, true);
        Call(Native::RenderScriptCams, true, false, 0, true, false);
        if (shot.gait) {  // 150 m straight ahead of the heading of the shot, at the game's own gait value (walk 1, run 2, sprint 3)
            Call(Native::ClearPedTasks, ped);
            const float headingRadians = shot.heading * 0.0174533f;
            Call(Native::GoStraightToCoord, ped, rootX - std::sin(headingRadians) * 150.0f, rootY + std::cos(headingRadians) * 150.0f, rootZ,
                 static_cast<float>(shot.gait), -1, shot.heading, 0.5f);
        }
        // Keep the HUD hidden every frame for the whole hold (the radar comes back if hidden only once).
        const ULONGLONG until = GetTickCount64() + (shot.holdMs > 0 ? static_cast<ULONGLONG>(shot.holdMs) : static_cast<ULONGLONG>(hold));
        ULONGLONG nextPosition = 0;
        while (GetTickCount64() < until) {
            if (shot.gait && GetTickCount64() >= nextPosition) {  // where the ped is, once a second: it has to leave the starting place
                nextPosition = GetTickCount64() + 1000;
                float now[3];
                if (PedPosition(ped, now))
                    Log("Shot %d: run %.1f m from the start (%.2f %.2f)", index, std::hypot(now[0] - rootX, now[1] - rootY), now[0], now[1]);
            }
            Call(Native::DisplayRadar, false);
            Call(Native::DisplayHud, false);
            static const int hidden[] = {1, 3, 6, 7, 8, 9, 13};
            for (int id : hidden) Call(Native::HideHudComponent, id);
            Wait(0);
        }
        if (shot.gait) Call(Native::ClearPedTasks, ped);
        ++shots;
    }
    shotLabel[0] = 0;  // the label belongs to the photos
    Call(Native::RenderScriptCams, false, false, 0, true, false);
    if (cam) Call(Native::DestroyCam, cam, false);
    Call(Native::DisplayRadar, true);
    Call(Native::DisplayHud, true);
    if (ped) {
        Call(Native::FreezePosition, ped, false);
        if (!keepInvincible) Call(Native::SetInvincible, ped, false);
    }
    Log("Scenes done: %d shot(s)", shots);
}

// Same "world ready" test as the Legacy autotest: no loading screen, no character switch, the player ped exists, for 4 s in a row.
bool WaitForWorld() {
    ULONGLONG readySince = 0;
    const ULONGLONG start = GetTickCount64();
    while (GetTickCount64() - start < 240000) {
        auto ped = Call(Native::PlayerPedId);
        const uint32_t pedHandle = ped ? static_cast<uint32_t>(*ped) : 0;
        auto loading = Call(Native::LoadingScreen);
        const bool noLoading = loading && !static_cast<uint32_t>(*loading);
        auto switching = Call(Native::SwitchInProgress);
        const bool noSwitch = switching && !static_cast<uint32_t>(*switching);
        auto exists = Call(Native::EntityExists, pedHandle);
        if (noLoading && noSwitch && exists && static_cast<uint32_t>(*exists)) {
            if (!readySince) readySince = GetTickCount64();
            if (GetTickCount64() - readySince >= 4000) {
                Log("World ready after %llu ms", GetTickCount64() - start);
                return true;
            }
        } else {
            readySince = 0;
        }
        Wait(250);
    }
    Log("Timeout: world not ready in 240000 ms");
    return false;
}

// Name or 0x hash -> model hash (0 when it cannot be read).
uint32_t ModelHash(const wchar_t* name) {
    uint32_t hash = 0;
    if (name[0] == L'0' && (name[1] == L'x' || name[1] == L'X')) ParseNumber(name, 16, hash);
    else hash = JoaatLower(name);
    return hash;
}

// Request, switch to and release one model. Returns true when the player ped changed model.
bool SwitchTo(uint32_t hash, uint32_t player) {
    Log("REQUEST_MODEL 0x%08X (player=%u)", hash, player);
    Call(Native::RequestModel, hash);
    bool success = false;
    if (WaitForModel(hash)) {
        Log("SET_PLAYER_MODEL %u 0x%08X", player, hash);
        Call(Native::SetPlayerModel, player, hash);
        auto result = Call(Native::PlayerPedId);
        const uint32_t ped = result ? static_cast<uint32_t>(*result) : 0;
        if (ped) {
            Log("SET_PED_DEFAULT_COMPONENT_VARIATION %u", ped);
            Call(Native::DefaultComponents, ped);
            success = true;
        } else {
            Log("Failed: no ped after SET_PLAYER_MODEL");
        }
    }
    Call(Native::ReleaseModel, hash);
    return success;
}

// `models=a,b,c` visits every model in one game session; plain `model=a` still works.
void SwitchOnce() {
    wchar_t list[256], delay[256];
    if (!ReadValue(L"models", list) || !list[0]) {
        if (!ReadValue(L"model", list) || !list[0]) {
            Log("Skipped: missing INI or missing, empty or oversized model");
            return;
        }
    }
    uint32_t ms = 0;
    if (!ReadValue(L"delay_ms", delay) || (*delay && !ParseNumber(delay, 10, ms))) {
        Log("Skipped: invalid delay_ms");
        return;
    }
    wchar_t* names[16];
    int count = 0;
    wchar_t* context = nullptr;
    for (wchar_t* token = wcstok_s(list, L",", &context); token && count < 16; token = wcstok_s(nullptr, L",", &context)) {
        token += wcsspn(token, L" \t");
        for (size_t n = wcslen(token); n && (token[n - 1] == L' ' || token[n - 1] == L'\t'); --n) token[n - 1] = 0;
        if (*token) names[count++] = token;
    }
    Log("%d model(s), delay_ms=%u", count, ms);
    if (!WaitForWorld()) return;
    if (ms) Wait(ms);
    auto who = Call(Native::PlayerId);
    if (!who) {
        Log("Failed: no PLAYER_ID result");
        return;
    }
    // Player index zero is valid. Copy it before the next native call.
    const uint32_t player = static_cast<uint32_t>(*who);
    int done = 0;
    for (int index = 0; index < count; ++index) {
        const uint32_t hash = ModelHash(names[index]);
        if (!hash) { Log("Model %d/%d %ls skipped: unreadable name", index + 1, count, names[index]); continue; }
        Log("Model %d/%d: %ls hash=0x%08X", index + 1, count, names[index], hash);
        SetModelForLabel(index + 1, count, names[index]);
        if (SwitchTo(hash, player)) { RunShots(); ++done; }
    }
    if (done) Log("Success: %d of %d model(s) done", done, count);
}

void ScriptMain() {
    if (!started) {
        started = true;
        Log("ScriptMain started");
        SwitchOnce();
        Log("Idle");
    }
    for (;;) Wait(1000);
}

// The ASI loader loads plugins alphabetically, before ScriptHookV.dll is in the process: wait for it on a thread (never inside
// DllMain, which holds the loader lock), then register the script.
DWORD WINAPI RegisterWhenReady(LPVOID param) {
    HMODULE self = static_cast<HMODULE>(param);
    for (int tries = 0; tries < 600 && !GetModuleHandleW(L"ScriptHookV.dll"); ++tries) Sleep(500);
    if (!shv.Bind()) {
        Log("Skipped: missing ScriptHookV.dll or incomplete script/native table");
        return 0;
    }
    Sleep(1000);  // let ScriptHookV finish its own start-up before registering
    shv.scriptRegister(self, ScriptMain);
    registered = true;
    Log("ScriptMain registered (ScriptHookV found after waiting)");
    return 0;
}
} // namespace

BOOL APIENTRY DllMain(HMODULE self, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        if (!SetPaths(self)) return FALSE;
        HANDLE thread = CreateThread(nullptr, 0, RegisterWhenReady, self, 0, nullptr);
        if (thread) CloseHandle(thread);
    } else if (reason == DLL_PROCESS_DETACH && registered && shv.scriptUnregister) {
        shv.scriptUnregister(self);
    }
    return TRUE;
}
