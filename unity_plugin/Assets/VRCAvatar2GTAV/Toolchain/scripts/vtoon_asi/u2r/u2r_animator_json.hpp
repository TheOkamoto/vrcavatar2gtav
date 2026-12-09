#pragma once
/*
 * u2r_animator_json.hpp
 * =======================
 * Lightweight header-only JSON parser (UTF-8 + \uXXXX escapes) and on-demand
 * `VANI` v1 binary animation clip pack reader (`animator_clips.bin`) for the
 * GTA V VRChat Animator runtime. Zero third-party dependencies.
 */

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace gtav_vtoon {

enum class JsonKind : uint8_t {
    NullVal = 0,
    BoolVal = 1,
    NumberVal = 2,
    StringVal = 3,
    ArrayVal = 4,
    ObjectVal = 5
};

struct JsonValue {
    JsonKind kind = JsonKind::NullVal;
    bool boolVal = false;
    double numVal = 0.0;
    std::string strVal;
    std::vector<JsonValue> arrVal;
    std::vector<std::pair<std::string, JsonValue>> objVal;

    const JsonValue* Find(const char* keyName) const {
        if (kind != JsonKind::ObjectVal || !keyName) return nullptr;
        for (const auto& pairItem : objVal) {
            if (pairItem.first == keyName) return &pairItem.second;
        }
        return nullptr;
    }

    std::string Str(const char* keyName, const std::string& fallbackVal = "") const {
        const JsonValue* foundPtr = Find(keyName);
        if (foundPtr && foundPtr->kind == JsonKind::StringVal) return foundPtr->strVal;
        return fallbackVal;
    }

    double Num(const char* keyName, double fallbackVal = 0.0) const {
        const JsonValue* foundPtr = Find(keyName);
        if (!foundPtr) return fallbackVal;
        if (foundPtr->kind == JsonKind::NumberVal) return foundPtr->numVal;
        if (foundPtr->kind == JsonKind::BoolVal) return foundPtr->boolVal ? 1.0 : 0.0;
        return fallbackVal;
    }

    float Flt(const char* keyName, float fallbackVal = 0.0f) const {
        return static_cast<float>(Num(keyName, static_cast<double>(fallbackVal)));
    }

    // Out-of-range, NaN or infinite numbers fall back or saturate: a plain cast of them is undefined behaviour.
    int Int(const char* keyName, int fallbackVal = 0) const {
        const double raw = Num(keyName, static_cast<double>(fallbackVal));
        if (!(raw == raw)) return fallbackVal;
        if (raw >= 2147483647.0) return 2147483647;
        if (raw <= -2147483648.0) return (-2147483647 - 1);
        return static_cast<int>(std::llround(raw));
    }

    // Non-negative whole number (file offsets and sizes); negative, NaN and huge values read as 0 / the limit.
    uint64_t U64(const char* keyName, uint64_t limit = 9007199254740992ull) const {
        const double raw = Num(keyName, 0.0);
        if (!(raw > 0.0)) return 0u;
        if (raw >= static_cast<double>(limit)) return limit;
        return static_cast<uint64_t>(raw);
    }

    bool Bool(const char* keyName, bool fallbackVal = false) const {
        const JsonValue* foundPtr = Find(keyName);
        if (!foundPtr) return fallbackVal;
        if (foundPtr->kind == JsonKind::BoolVal) return foundPtr->boolVal;
        if (foundPtr->kind == JsonKind::NumberVal) return foundPtr->numVal != 0.0;
        return fallbackVal;
    }
};

class JsonParser {
public:
    explicit JsonParser(const std::string& sourceText) : srcText_(sourceText) {}

    bool Parse(JsonValue& outRoot) {
        SkipSpace();
        if (!ParseValue(outRoot, 0)) return false;
        SkipSpace();
        return curPos_ == srcText_.size();
    }

private:
    static constexpr int kMaxNestDepth = 96;

    void SkipSpace() {
        while (curPos_ < srcText_.size()) {
            const unsigned char rawChr = static_cast<unsigned char>(srcText_[curPos_]);
            if (rawChr == ' ' || rawChr == '\t' || rawChr == '\r' || rawChr == '\n') {
                ++curPos_;
            } else {
                break;
            }
        }
    }

    bool MatchLiteral(const char* litText) {
        const size_t litLen = std::strlen(litText);
        if (curPos_ + litLen > srcText_.size()) return false;
        if (srcText_.compare(curPos_, litLen, litText) != 0) return false;
        curPos_ += litLen;
        return true;
    }

    static void AppendUtf8Codepoint(std::string& dstText, uint32_t codePoint) {
        if (codePoint <= 0x7Fu) {
            dstText.push_back(static_cast<char>(codePoint));
        } else if (codePoint <= 0x7FFu) {
            dstText.push_back(static_cast<char>(0xC0u | (codePoint >> 6)));
            dstText.push_back(static_cast<char>(0x80u | (codePoint & 0x3Fu)));
        } else if (codePoint <= 0xFFFFu) {
            dstText.push_back(static_cast<char>(0xE0u | (codePoint >> 12)));
            dstText.push_back(static_cast<char>(0x80u | ((codePoint >> 6) & 0x3Fu)));
            dstText.push_back(static_cast<char>(0x80u | (codePoint & 0x3Fu)));
        } else if (codePoint <= 0x10FFFFu) {
            dstText.push_back(static_cast<char>(0xF0u | (codePoint >> 18)));
            dstText.push_back(static_cast<char>(0x80u | ((codePoint >> 12) & 0x3Fu)));
            dstText.push_back(static_cast<char>(0x80u | ((codePoint >> 6) & 0x3Fu)));
            dstText.push_back(static_cast<char>(0x80u | (codePoint & 0x3Fu)));
        }
    }

    bool ParseHex4(uint32_t& outHex) {
        if (curPos_ + 4 > srcText_.size()) return false;
        uint32_t accVal = 0u;
        for (int digitIdx = 0; digitIdx < 4; ++digitIdx) {
            const char hexChr = srcText_[curPos_++];
            uint32_t nibVal = 0u;
            if (hexChr >= '0' && hexChr <= '9') nibVal = static_cast<uint32_t>(hexChr - '0');
            else if (hexChr >= 'a' && hexChr <= 'f') nibVal = static_cast<uint32_t>(hexChr - 'a' + 10);
            else if (hexChr >= 'A' && hexChr <= 'F') nibVal = static_cast<uint32_t>(hexChr - 'A' + 10);
            else return false;
            accVal = (accVal << 4) | nibVal;
        }
        outHex = accVal;
        return true;
    }

    bool ParseString(std::string& outStr) {
        if (curPos_ >= srcText_.size() || srcText_[curPos_] != '"') return false;
        ++curPos_;
        outStr.clear();
        while (curPos_ < srcText_.size()) {
            const char rawChr = srcText_[curPos_++];
            if (rawChr == '"') return true;
            if (rawChr == '\\') {
                if (curPos_ >= srcText_.size()) return false;
                const char escChr = srcText_[curPos_++];
                switch (escChr) {
                    case '"': outStr.push_back('"'); break;
                    case '\\': outStr.push_back('\\'); break;
                    case '/': outStr.push_back('/'); break;
                    case 'b': outStr.push_back('\b'); break;
                    case 'f': outStr.push_back('\f'); break;
                    case 'n': outStr.push_back('\n'); break;
                    case 'r': outStr.push_back('\r'); break;
                    case 't': outStr.push_back('\t'); break;
                    case 'u': {
                        uint32_t unitOne = 0u;
                        if (!ParseHex4(unitOne)) return false;
                        if (unitOne >= 0xD800u && unitOne <= 0xDBFFu &&
                            curPos_ + 2 <= srcText_.size() &&
                            srcText_[curPos_] == '\\' && srcText_[curPos_ + 1] == 'u') {
                            curPos_ += 2;
                            uint32_t unitTwo = 0u;
                            if (!ParseHex4(unitTwo)) return false;
                            if (unitTwo >= 0xDC00u && unitTwo <= 0xDFFFu) {
                                const uint32_t fullCode = 0x10000u + (((unitOne - 0xD800u) << 10) | (unitTwo - 0xDC00u));
                                AppendUtf8Codepoint(outStr, fullCode);
                            } else {  // a high surrogate that no low one follows is U+FFFD; the second escape stands on its own
                                AppendUtf8Codepoint(outStr, 0xFFFDu);
                                AppendUtf8Codepoint(outStr, (unitTwo >= 0xD800u && unitTwo <= 0xDFFFu) ? 0xFFFDu : unitTwo);
                            }
                        } else if (unitOne >= 0xD800u && unitOne <= 0xDFFFu) {  // lone surrogate: not a character
                            AppendUtf8Codepoint(outStr, 0xFFFDu);
                        } else {
                            AppendUtf8Codepoint(outStr, unitOne);
                        }
                        break;
                    }
                    default: outStr.push_back(escChr); break;
                }
            } else {
                outStr.push_back(rawChr);
            }
        }
        return false;
    }

    bool ParseNumber(double& outNum) {
        const size_t startPos = curPos_;
        if (curPos_ < srcText_.size() && srcText_[curPos_] == '-') ++curPos_;
        while (curPos_ < srcText_.size() && srcText_[curPos_] >= '0' && srcText_[curPos_] <= '9') ++curPos_;
        if (curPos_ < srcText_.size() && srcText_[curPos_] == '.') {
            ++curPos_;
            while (curPos_ < srcText_.size() && srcText_[curPos_] >= '0' && srcText_[curPos_] <= '9') ++curPos_;
        }
        if (curPos_ < srcText_.size() && (srcText_[curPos_] == 'e' || srcText_[curPos_] == 'E')) {
            ++curPos_;
            if (curPos_ < srcText_.size() && (srcText_[curPos_] == '+' || srcText_[curPos_] == '-')) ++curPos_;
            while (curPos_ < srcText_.size() && srcText_[curPos_] >= '0' && srcText_[curPos_] <= '9') ++curPos_;
        }
        if (curPos_ == startPos) return false;
        const std::string numSlice = srcText_.substr(startPos, curPos_ - startPos);
        char* endPtr = nullptr;
        outNum = std::strtod(numSlice.c_str(), &endPtr);
        return endPtr != numSlice.c_str();
    }

    bool ParseValue(JsonValue& outVal, int nestDepth) {
        if (nestDepth > kMaxNestDepth) return false;
        SkipSpace();
        if (curPos_ >= srcText_.size()) return false;
        const char headChr = srcText_[curPos_];
        if (headChr == 'n') {
            if (!MatchLiteral("null")) return false;
            outVal.kind = JsonKind::NullVal;
            return true;
        }
        if (headChr == 't') {
            if (!MatchLiteral("true")) return false;
            outVal.kind = JsonKind::BoolVal;
            outVal.boolVal = true;
            return true;
        }
        if (headChr == 'f') {
            if (!MatchLiteral("false")) return false;
            outVal.kind = JsonKind::BoolVal;
            outVal.boolVal = false;
            return true;
        }
        if (headChr == '"') {
            outVal.kind = JsonKind::StringVal;
            return ParseString(outVal.strVal);
        }
        if (headChr == '[') {
            ++curPos_;
            outVal.kind = JsonKind::ArrayVal;
            outVal.arrVal.clear();
            SkipSpace();
            if (curPos_ < srcText_.size() && srcText_[curPos_] == ']') {
                ++curPos_;
                return true;
            }
            for (;;) {
                JsonValue elemVal;
                if (!ParseValue(elemVal, nestDepth + 1)) return false;
                outVal.arrVal.push_back(std::move(elemVal));
                SkipSpace();
                if (curPos_ >= srcText_.size()) return false;
                if (srcText_[curPos_] == ']') {
                    ++curPos_;
                    return true;
                }
                if (srcText_[curPos_] != ',') return false;
                ++curPos_;
            }
        }
        if (headChr == '{') {
            ++curPos_;
            outVal.kind = JsonKind::ObjectVal;
            outVal.objVal.clear();
            SkipSpace();
            if (curPos_ < srcText_.size() && srcText_[curPos_] == '}') {
                ++curPos_;
                return true;
            }
            for (;;) {
                SkipSpace();
                std::string fieldKey;
                if (!ParseString(fieldKey)) return false;
                SkipSpace();
                if (curPos_ >= srcText_.size() || srcText_[curPos_] != ':') return false;
                ++curPos_;
                JsonValue fieldVal;
                if (!ParseValue(fieldVal, nestDepth + 1)) return false;
                outVal.objVal.emplace_back(std::move(fieldKey), std::move(fieldVal));
                SkipSpace();
                if (curPos_ >= srcText_.size()) return false;
                if (srcText_[curPos_] == '}') {
                    ++curPos_;
                    return true;
                }
                if (srcText_[curPos_] != ',') return false;
                ++curPos_;
            }
        }
        outVal.kind = JsonKind::NumberVal;
        return ParseNumber(outVal.numVal);
    }

    const std::string& srcText_;
    size_t curPos_ = 0;
};

inline bool ReadTextFileUtf8(const std::string& filePath, std::string& outText) {
    std::ifstream inFile(filePath, std::ios::binary);
    if (!inFile.is_open()) return false;
    inFile.seekg(0, std::ios::end);
    const std::streamoff fileBytes = inFile.tellg();
    if (fileBytes <= 0 || fileBytes > 64 * 1024 * 1024) return false;
    inFile.seekg(0, std::ios::beg);
    outText.resize(static_cast<size_t>(fileBytes));
    inFile.read(&outText[0], fileBytes);
    if (outText.size() >= 3 &&
        static_cast<unsigned char>(outText[0]) == 0xEFu &&
        static_cast<unsigned char>(outText[1]) == 0xBBu &&
        static_cast<unsigned char>(outText[2]) == 0xBFu) {
        outText.erase(0, 3);
    }
    return true;
}

inline bool ParseJsonFile(const std::string& filePath, JsonValue& outRoot) {
    std::string fileText;
    if (!ReadTextFileUtf8(filePath, fileText)) return false;
    JsonParser parserInst(fileText);
    return parserInst.Parse(outRoot);
}

// ---------------------------------------------------------------------------
// VANI v1 Binary Animation Clip Pack Reader (`animator_clips.bin`)
// ---------------------------------------------------------------------------
static constexpr uint8_t kVaniChanObjectToggle = 1u;
static constexpr uint8_t kVaniChanBlendshape = 2u;
static constexpr uint8_t kVaniChanMaterialProp = 3u;
static constexpr uint8_t kVaniChanAnimatorParam = 4u;
static constexpr uint8_t kVaniChanTransformPos = 5u;
static constexpr uint8_t kVaniChanTransformRot = 6u;
static constexpr uint8_t kVaniChanTransformEuler = 7u;
static constexpr uint8_t kVaniChanTransformScale = 8u;
static constexpr uint8_t kVaniChanOtherFloat = 9u;

struct VaniFloatKey {
    float keyTime = 0.0f;
    float keyVal = 0.0f;
    float inSlope = 0.0f;
    float outSlope = 0.0f;
};

struct VaniFloatCurve {
    uint8_t chanKind = 0u;
    std::string primaryName;
    std::string secondaryName;
    std::vector<VaniFloatKey> keys;
};

struct VaniClipData {
    std::vector<VaniFloatCurve> floatCurves;
};

inline float EvaluateVaniFloatCurve(const VaniFloatCurve& curveRef, float sampleTime) {
    const size_t keyCount = curveRef.keys.size();
    if (keyCount == 0u) return 0.0f;
    if (keyCount == 1u || sampleTime <= curveRef.keys.front().keyTime) return curveRef.keys.front().keyVal;
    if (sampleTime >= curveRef.keys.back().keyTime) return curveRef.keys.back().keyVal;
    size_t lowIdx = 0u;
    size_t highIdx = keyCount - 1u;
    while (lowIdx + 1u < highIdx) {
        const size_t midIdx = (lowIdx + highIdx) >> 1;
        if (curveRef.keys[midIdx].keyTime <= sampleTime) lowIdx = midIdx;
        else highIdx = midIdx;
    }
    const VaniFloatKey& leftKey = curveRef.keys[lowIdx];
    const VaniFloatKey& rightKey = curveRef.keys[highIdx];
    const float spanSec = rightKey.keyTime - leftKey.keyTime;
    if (spanSec <= 1e-6f) return leftKey.keyVal;
    // Unity writes an infinite tangent for a step (every on/off key): hold the left value, a cubic would give NaN
    if (!std::isfinite(leftKey.outSlope) || !std::isfinite(rightKey.inSlope)) return leftKey.keyVal;
    const float normT = (sampleTime - leftKey.keyTime) / spanSec;
    const float sqrT = normT * normT;
    const float cubeT = sqrT * normT;
    const float basis00 = 2.0f * cubeT - 3.0f * sqrT + 1.0f;
    const float basis10 = cubeT - 2.0f * sqrT + normT;
    const float basis01 = -2.0f * cubeT + 3.0f * sqrT;
    const float basis11 = cubeT - sqrT;
    return basis00 * leftKey.keyVal + basis10 * spanSec * leftKey.outSlope +
           basis01 * rightKey.keyVal + basis11 * spanSec * rightKey.inSlope;
}

class VaniClipPackReader {
public:
    bool Open(const std::string& binPath) {
        Close();
        std::ifstream binFile(binPath, std::ios::binary);
        if (!binFile.is_open()) return false;
        char magicBuf[4] = {};
        uint32_t packVer = 0u;
        uint32_t clipCount = 0u;
        uint64_t strTableOff = 0ull;
        uint64_t tocOff = 0ull;
        binFile.read(magicBuf, 4);
        binFile.read(reinterpret_cast<char*>(&packVer), sizeof(packVer));
        binFile.read(reinterpret_cast<char*>(&clipCount), sizeof(clipCount));
        // Same order as animator_pack_layer._HEADER_STRUCT: the TOC offset first, then the string table
        binFile.read(reinterpret_cast<char*>(&tocOff), sizeof(tocOff));
        binFile.read(reinterpret_cast<char*>(&strTableOff), sizeof(strTableOff));
        if (!binFile.good() || std::memcmp(magicBuf, "VANI", 4) != 0 || packVer != 1u) return false;

        binFile.seekg(static_cast<std::streamoff>(strTableOff), std::ios::beg);
        uint32_t strCount = 0u;
        binFile.read(reinterpret_cast<char*>(&strCount), sizeof(strCount));
        if (!binFile.good() || strCount > 500000u) return false;
        stringPool_.resize(strCount);
        for (uint32_t strIdx = 0u; strIdx < strCount; ++strIdx) {
            uint32_t byteLen = 0u;
            binFile.read(reinterpret_cast<char*>(&byteLen), sizeof(byteLen));
            if (!binFile.good() || byteLen > 65536u) return false;
            stringPool_[strIdx].resize(byteLen);
            if (byteLen > 0u) binFile.read(&stringPool_[strIdx][0], static_cast<std::streamsize>(byteLen));
        }
        // The whole pack stays in memory: GetClip runs inside the game's script frame and must never touch the disk
        binFile.clear();
        binFile.seekg(0, std::ios::end);
        const std::streamoff packBytes = binFile.tellg();
        if (packBytes <= 0 || packBytes > static_cast<std::streamoff>(256u << 20)) return false;
        packData_.resize(static_cast<size_t>(packBytes));
        binFile.seekg(0, std::ios::beg);
        binFile.read(reinterpret_cast<char*>(packData_.data()), static_cast<std::streamsize>(packBytes));
        if (!binFile.good()) return false;
        isOpen_ = true;
        return true;
    }

    void Close() {
        isOpen_ = false;
        packData_.clear();
        stringPool_.clear();
        clipCache_.clear();
    }

    bool IsOpen() const { return isOpen_; }

    // Decoded once and kept until Close: an avatar can sample far more clips in one frame than any small cache holds
    const VaniClipData* GetClip(uint64_t packOffset, uint32_t packSize) {
        if (!isOpen_ || packOffset == 0ull || packSize < 4u) return nullptr;
        auto foundIter = clipCache_.find(packOffset);
        if (foundIter != clipCache_.end()) return &foundIter->second;
        VaniClipData decodedClip;
        if (!ReadClipRecord(packOffset, packSize, decodedClip)) decodedClip.floatCurves.clear();  // a bad record is not retried
        auto insRes = clipCache_.emplace(packOffset, std::move(decodedClip));
        return &insRes.first->second;
    }

private:
    const std::string& PoolStr(uint32_t strIdx) const {
        static const std::string kEmptyStr;
        return strIdx < stringPool_.size() ? stringPool_[strIdx] : kEmptyStr;
    }

    bool ReadClipRecord(uint64_t packOffset, uint32_t packSize, VaniClipData& outClip) const {
        if (packOffset >= packData_.size() || packSize > packData_.size() - static_cast<size_t>(packOffset)) return false;
        const uint8_t* rawBuf = packData_.data() + static_cast<size_t>(packOffset);
        const size_t rawSize = packSize;

        size_t readOff = 0u;
        auto readPod = [&](auto& dstVal) -> bool {
            if (readOff + sizeof(dstVal) > rawSize) return false;
            std::memcpy(&dstVal, rawBuf + readOff, sizeof(dstVal));
            readOff += sizeof(dstVal);
            return true;
        };

        uint32_t curveCount = 0u;
        if (!readPod(curveCount) || curveCount > 65536u) return false;
        outClip.floatCurves.reserve(curveCount);
        for (uint32_t curveIdx = 0u; curveIdx < curveCount; ++curveIdx) {
            uint8_t chanKind = 0u;
            uint32_t primId = 0u;
            uint32_t secId = 0u;
            uint8_t keyMode = 0u;
            uint32_t keyCount = 0u;
            if (!readPod(chanKind) || !readPod(primId) || !readPod(secId) || !readPod(keyMode) || !readPod(keyCount)) {
                return false;
            }
            if (keyMode == 0u || keyMode == 1u) {
                // A truncated or corrupt pack must fail the clip, not allocate gigabytes for a bogus key count
                const size_t keyBytes = (keyMode == 1u) ? 4u * sizeof(float) : 2u * sizeof(float);
                if (static_cast<size_t>(keyCount) > (rawSize - readOff) / keyBytes) return false;
                VaniFloatCurve curveItem;
                curveItem.chanKind = chanKind;
                curveItem.primaryName = PoolStr(primId);
                curveItem.secondaryName = PoolStr(secId);
                curveItem.keys.resize(keyCount);
                for (uint32_t keyIdx = 0u; keyIdx < keyCount; ++keyIdx) {
                    VaniFloatKey& keyRef = curveItem.keys[keyIdx];
                    if (!readPod(keyRef.keyTime) || !readPod(keyRef.keyVal)) return false;
                    if (keyMode == 1u) {
                        if (!readPod(keyRef.inSlope) || !readPod(keyRef.outSlope)) return false;
                    }
                }
                outClip.floatCurves.push_back(std::move(curveItem));
            } else if (keyMode == 2u) {
                const size_t skipBytes = static_cast<size_t>(keyCount) * 4u * sizeof(float);
                if (readOff + skipBytes > rawSize) return false;
                readOff += skipBytes;
            } else if (keyMode == 3u) {
                const size_t skipBytes = static_cast<size_t>(keyCount) * 5u * sizeof(float);
                if (readOff + skipBytes > rawSize) return false;
                readOff += skipBytes;
            } else {
                return false;
            }
        }
        return true;
    }

    bool isOpen_ = false;
    std::vector<uint8_t> packData_;
    std::vector<std::string> stringPool_;
    std::unordered_map<uint64_t, VaniClipData> clipCache_;
};

}  // namespace gtav_vtoon
