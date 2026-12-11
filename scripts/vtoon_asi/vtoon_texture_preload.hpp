#pragma once
/*
 * vtoon_texture_preload.hpp
 * ===========================
 * Decodes and creates each character's VToon textures on a worker thread. Doing it at the first draw of the avatar
 * held the render thread for about 100 ms with the game on a hard disk. The D3D11 device is free-threaded; a device
 * created single-threaded loads on the caller instead.
 */

#include <d3d11.h>

#include <atomic>
#include <map>
#include <memory>
#include <string>
#include <thread>

#include "vtoon_bump2nd.hpp"
#include "vtoon_config.hpp"

namespace gtav_vtoon {

class VToonTexturePreload {
public:
    // True once the profile holds its textures; false while they are still loading (the caller asks again next draw)
    bool Take(VToonCharacterProfile& profile, ID3D11Device* d3dDevice) {
        const std::string wanted = profile.lutPngPath + "|" + profile.matcapPngPath + "|" + profile.shadowPngPath +
                                   "|" + profile.bump2ndPngPath + "|" + profile.furPngPath + "|" + profile.emisPngPath;
        std::shared_ptr<Job>& job = jobs_[profile.charId];
        if (!job || job->wanted != wanted) {
            job = std::make_shared<Job>();
            job->wanted = wanted;
            job->lutPath = profile.lutPngPath;
            job->matcapPath = profile.matcapPngPath;
            job->shadowPath = profile.shadowPngPath;
            job->bumpPath = profile.bump2ndPngPath;
            job->furPath = profile.furPngPath;
            job->emisPath = profile.emisPngPath;
            d3dDevice->AddRef();
            job->device = d3dDevice;
            if (d3dDevice->GetCreationFlags() & D3D11_CREATE_DEVICE_SINGLETHREADED) {
                job->Load();
            } else {
                std::thread([loading = job]() { loading->Load(); }).detach();
            }
        }
        if (!job->ready.load(std::memory_order_acquire)) return false;
        profile.lutSrv = Job::HandOver(job->lutSrv);
        profile.matcapSrv = Job::HandOver(job->matcapSrv);
        profile.shadowSrv = Job::HandOver(job->shadowSrv);
        profile.bump2ndSrv = Job::HandOver(job->bumpSrv);
        profile.furSrv = Job::HandOver(job->furSrv);
        profile.emisSrv = Job::HandOver(job->emisSrv);
        profile.matcapLayout = (job->matcapWidth >= 768u) ? 2u : (job->matcapWidth >= 384u ? 1u : 0u);
        profile.texturesAttempted = true;
        profile.furAttempted = true;
        jobs_.erase(profile.charId);
        return true;
    }

private:
    struct Job {
        std::string wanted, lutPath, matcapPath, shadowPath, bumpPath, furPath, emisPath;
        ID3D11Device* device = nullptr;
        ID3D11ShaderResourceView* lutSrv = nullptr;
        ID3D11ShaderResourceView* matcapSrv = nullptr;
        ID3D11ShaderResourceView* shadowSrv = nullptr;
        ID3D11ShaderResourceView* bumpSrv = nullptr;
        ID3D11ShaderResourceView* furSrv = nullptr;
        ID3D11ShaderResourceView* emisSrv = nullptr;
        UINT matcapWidth = 0;
        std::atomic<bool> ready{false};

        void Load() {
            lutSrv = LoadPngFileToSrv(device, lutPath, true);
            matcapSrv = LoadPngFileToSrv(device, matcapPath, false, &matcapWidth);
            shadowSrv = LoadPngFileToSrv(device, shadowPath, true);  // optional AO/strength map
            bumpSrv = VToonBump2nd::LoadStrip(device, bumpPath);    // optional Normal Map 2nd
            if (!furPath.empty()) furSrv = VToonBump2nd::LoadStrip(device, furPath);
            if (!emisPath.empty()) emisSrv = VToonBump2nd::LoadStrip(device, emisPath);
            ready.store(true, std::memory_order_release);
        }

        static ID3D11ShaderResourceView* HandOver(ID3D11ShaderResourceView*& held) {
            ID3D11ShaderResourceView* handed = held;
            held = nullptr;
            return handed;
        }

        ~Job() {  // textures nobody took (the INI changed while they loaded)
            for (ID3D11ShaderResourceView* srv : {lutSrv, matcapSrv, shadowSrv, bumpSrv, furSrv, emisSrv}) {
                if (srv) srv->Release();
            }
            if (device) device->Release();
        }
    };

    std::map<int, std::shared_ptr<Job>> jobs_;  // guarded by the engine's state mutex
};

}  // namespace gtav_vtoon
