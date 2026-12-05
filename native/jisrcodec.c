/*
 * jisrcodec - tiny native helper for Jisr remote desktop.
 *   - BGRA <-> I420 colour conversion (with optional down-scaling)
 *   - H.264 encode / decode through Cisco OpenH264 (BSD licence)
 *   - Windows: DXGI Desktop Duplication screen capture
 * Exposes a plain C API used from Python with ctypes.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include "wels/codec_api.h"

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif

static inline uint8_t clamp8(int v) { return v < 0 ? 0 : (v > 255 ? 255 : (uint8_t)v); }

/* Full-range BT.601 (JPEG) - we control both ends, so full range keeps text crisp. */
static void bgra_to_i420(const uint8_t *src, int stride, int sw, int sh,
                         uint8_t *y, uint8_t *u, uint8_t *v, int w, int h)
{
    if (sw == w && sh == h) {
        for (int j = 0; j < h; j += 2) {
            const uint8_t *r0 = src + (size_t)j * stride;
            const uint8_t *r1 = src + (size_t)(j + 1 < h ? j + 1 : j) * stride;
            uint8_t *y0 = y + (size_t)j * w, *y1 = y + (size_t)(j + 1 < h ? j + 1 : j) * w;
            uint8_t *uu = u + (size_t)(j / 2) * (w / 2), *vv = v + (size_t)(j / 2) * (w / 2);
            for (int i = 0; i < w; i += 2) {
                const uint8_t *p00 = r0 + i * 4, *p01 = p00 + 4, *p10 = r1 + i * 4, *p11 = p10 + 4;
                y0[i]     = (uint8_t)((19595 * p00[2] + 38470 * p00[1] + 7471 * p00[0] + 32768) >> 16);
                y0[i + 1] = (uint8_t)((19595 * p01[2] + 38470 * p01[1] + 7471 * p01[0] + 32768) >> 16);
                y1[i]     = (uint8_t)((19595 * p10[2] + 38470 * p10[1] + 7471 * p10[0] + 32768) >> 16);
                y1[i + 1] = (uint8_t)((19595 * p11[2] + 38470 * p11[1] + 7471 * p11[0] + 32768) >> 16);
                int b = p00[0] + p01[0] + p10[0] + p11[0];
                int g = p00[1] + p01[1] + p10[1] + p11[1];
                int r = p00[2] + p01[2] + p10[2] + p11[2];
                uu[i / 2] = clamp8(((-11059 * r - 21709 * g + 32768 * b) >> 18) + 128);
                vv[i / 2] = clamp8(((32768 * r - 27439 * g - 5329 * b) >> 18) + 128);
            }
        }
        return;
    }
    /* scaled path: area-ish sampling (average of 2x2 source pixels around the mapped point) */
    int64_t fx = ((int64_t)sw << 16) / w, fy = ((int64_t)sh << 16) / h;
    for (int j = 0; j < h; j += 2) {
        for (int i = 0; i < w; i += 2) {
            int rs = 0, gs = 0, bs = 0;
            for (int dj = 0; dj < 2; dj++) {
                int sy = (int)(((int64_t)(j + dj) * fy) >> 16);
                int sy2 = sy + 1 < sh ? sy + 1 : sy;
                for (int di = 0; di < 2; di++) {
                    int sx = (int)(((int64_t)(i + di) * fx) >> 16);
                    int sx2 = sx + 1 < sw ? sx + 1 : sx;
                    const uint8_t *a = src + (size_t)sy * stride + sx * 4, *b = src + (size_t)sy * stride + sx2 * 4;
                    const uint8_t *c = src + (size_t)sy2 * stride + sx * 4, *d = src + (size_t)sy2 * stride + sx2 * 4;
                    int B = (a[0] + b[0] + c[0] + d[0] + 2) >> 2;
                    int G = (a[1] + b[1] + c[1] + d[1] + 2) >> 2;
                    int R = (a[2] + b[2] + c[2] + d[2] + 2) >> 2;
                    y[(size_t)(j + dj) * w + i + di] = (uint8_t)((19595 * R + 38470 * G + 7471 * B + 32768) >> 16);
                    rs += R; gs += G; bs += B;
                }
            }
            u[(size_t)(j / 2) * (w / 2) + i / 2] = clamp8(((-11059 * rs - 21709 * gs + 32768 * bs) >> 18) + 128);
            v[(size_t)(j / 2) * (w / 2) + i / 2] = clamp8(((32768 * rs - 27439 * gs - 5329 * bs) >> 18) + 128);
        }
    }
}

/* Chroma is up-sampled bilinearly (centre-sited, 3/4-1/4 weights) instead of repeating each
   sample over a 2x2 block - this keeps coloured text and edges much sharper. */
static void upsample_row(const uint8_t *c, int cw, int16_t *out, int w)
{
    for (int i = 0; i < w; i++) {
        int ci = i >> 1;
        int cn = (i & 1) ? (ci + 1 < cw ? ci + 1 : ci) : (ci > 0 ? ci - 1 : 0);
        out[i] = (int16_t)(3 * c[ci] + c[cn]);          /* x4 */
    }
}

static void i420_to_bgra(const uint8_t *y, int ys, const uint8_t *u, const uint8_t *v, int uvs,
                         uint8_t *dst, int w, int h)
{
    int cw = (w + 1) / 2, ch = (h + 1) / 2;
    int16_t *ua = (int16_t *)malloc(sizeof(int16_t) * w * 4);
    if (!ua) return;
    int16_t *ub = ua + w, *va = ua + 2 * w, *vb = ua + 3 * w;
    for (int j = 0; j < h; j++) {
        int cj = j >> 1;
        int cn = (j & 1) ? (cj + 1 < ch ? cj + 1 : cj) : (cj > 0 ? cj - 1 : 0);
        upsample_row(u + (size_t)cj * uvs, cw, ua, w);
        upsample_row(u + (size_t)cn * uvs, cw, ub, w);
        upsample_row(v + (size_t)cj * uvs, cw, va, w);
        upsample_row(v + (size_t)cn * uvs, cw, vb, w);
        const uint8_t *yr = y + (size_t)j * ys;
        uint8_t *d = dst + (size_t)j * w * 4;
        for (int i = 0; i < w; i++) {
            int U = ((3 * ua[i] + ub[i] + 8) >> 4) - 128;   /* /16 */
            int V = ((3 * va[i] + vb[i] + 8) >> 4) - 128;
            int Y = yr[i] << 16;
            d[0] = clamp8((Y + 116130 * U + 32768) >> 16);
            d[1] = clamp8((Y - 22554 * U - 46802 * V + 32768) >> 16);
            d[2] = clamp8((Y + 91881 * V + 32768) >> 16);
            d[3] = 255;
            d += 4;
        }
    }
    free(ua);
}

/* ===================================================================== encoder */
typedef struct {
    ISVCEncoder *enc;
    int w, h;
    uint8_t *yuv;
    uint8_t *out;
    int out_cap;
    long long ts;
} JEnc;

EXPORT void *jc_enc_new(int w, int h, float fps, int bitrate_kbps, int threads, int max_qp)
{
    JEnc *e = (JEnc *)calloc(1, sizeof(JEnc));
    if (!e) return NULL;
    w &= ~1; h &= ~1;
    e->w = w; e->h = h;
    if (WelsCreateSVCEncoder(&e->enc) != 0 || !e->enc) { free(e); return NULL; }
    {
        int quiet = WELS_LOG_QUIET;
        (*e->enc)->SetOption(e->enc, ENCODER_OPTION_TRACE_LEVEL, &quiet);
    }
    SEncParamExt p;
    (*e->enc)->GetDefaultParams(e->enc, &p);
    p.iUsageType = SCREEN_CONTENT_REAL_TIME;
    p.iPicWidth = w;
    p.iPicHeight = h;
    p.fMaxFrameRate = fps;
    p.iTargetBitrate = bitrate_kbps * 1000;
    p.iMaxBitrate = bitrate_kbps * 2000;
    p.iRCMode = RC_BITRATE_MODE;
    p.bEnableFrameSkip = false;
    p.iTemporalLayerNum = 1;
    p.iSpatialLayerNum = 1;
    p.uiIntraPeriod = 0;                  /* key frames only on request */
    p.eSpsPpsIdStrategy = CONSTANT_ID;
    p.iEntropyCodingModeFlag = 1;         /* CABAC: smaller frames */
    p.iMultipleThreadIdc = (unsigned short)(threads > 0 ? threads : 1);
    p.bEnableDenoise = false;
    p.bEnableBackgroundDetection = false;   /* not supported for screen content */
    p.bEnableAdaptiveQuant = false;
    p.bEnableSceneChangeDetect = true;
    p.iMaxQp = max_qp > 0 ? max_qp : 36;
    p.iMinQp = 10;
    p.sSpatialLayers[0].iVideoWidth = w;
    p.sSpatialLayers[0].iVideoHeight = h;
    p.sSpatialLayers[0].fFrameRate = fps;
    p.sSpatialLayers[0].iSpatialBitrate = p.iTargetBitrate;
    p.sSpatialLayers[0].iMaxSpatialBitrate = p.iMaxBitrate;
    p.sSpatialLayers[0].sSliceArgument.uiSliceMode = threads > 1 ? SM_FIXEDSLCNUM_SLICE : SM_SINGLE_SLICE;
    p.sSpatialLayers[0].sSliceArgument.uiSliceNum = (unsigned int)(threads > 1 ? threads : 1);
    if ((*e->enc)->InitializeExt(e->enc, &p) != 0) {
        WelsDestroySVCEncoder(e->enc); free(e); return NULL;
    }
    int quiet = WELS_LOG_QUIET;
    (*e->enc)->SetOption(e->enc, ENCODER_OPTION_TRACE_LEVEL, &quiet);
    int fmt = videoFormatI420;
    (*e->enc)->SetOption(e->enc, ENCODER_OPTION_DATAFORMAT, &fmt);
    e->yuv = (uint8_t *)malloc((size_t)w * h * 3 / 2);
    e->out_cap = 1 << 20;
    e->out = (uint8_t *)malloc(e->out_cap);
    return e;
}

/* returns: >0 bytes in *out, 0 = skipped, <0 = error.  *is_key set to 1 for IDR. */
EXPORT int jc_enc_frame(void *handle, const uint8_t *bgra, int stride, int sw, int sh,
                        int force_key, uint8_t **out, int *is_key)
{
    JEnc *e = (JEnc *)handle;
    int w = e->w, h = e->h;
    uint8_t *y = e->yuv, *u = y + (size_t)w * h, *v = u + (size_t)(w / 2) * (h / 2);
    bgra_to_i420(bgra, stride, sw, sh, y, u, v, w, h);
    if (force_key) (*e->enc)->ForceIntraFrame(e->enc, true);
    SSourcePicture pic;
    memset(&pic, 0, sizeof(pic));
    pic.iColorFormat = videoFormatI420;
    pic.iPicWidth = w; pic.iPicHeight = h;
    pic.iStride[0] = w; pic.iStride[1] = pic.iStride[2] = w / 2;
    pic.pData[0] = y; pic.pData[1] = u; pic.pData[2] = v;
    pic.uiTimeStamp = (e->ts += 33);
    SFrameBSInfo info;
    memset(&info, 0, sizeof(info));
    if ((*e->enc)->EncodeFrame(e->enc, &pic, &info) != cmResultSuccess) return -1;
    if (info.eFrameType == videoFrameTypeSkip || info.eFrameType == videoFrameTypeInvalid) return 0;
    int total = 0;
    for (int l = 0; l < info.iLayerNum; l++) {
        SLayerBSInfo *L = &info.sLayerInfo[l];
        for (int n = 0; n < L->iNalCount; n++) total += L->pNalLengthInByte[n];
    }
    if (total > e->out_cap) {
        e->out_cap = total * 2;
        e->out = (uint8_t *)realloc(e->out, e->out_cap);
        if (!e->out) return -1;
    }
    int pos = 0;
    for (int l = 0; l < info.iLayerNum; l++) {
        SLayerBSInfo *L = &info.sLayerInfo[l];
        int sz = 0;
        for (int n = 0; n < L->iNalCount; n++) sz += L->pNalLengthInByte[n];
        memcpy(e->out + pos, L->pBsBuf, sz);
        pos += sz;
    }
    *out = e->out;
    *is_key = info.eFrameType == videoFrameTypeIDR ? 1 : 0;
    return pos;
}

EXPORT void jc_enc_free(void *handle)
{
    JEnc *e = (JEnc *)handle;
    if (!e) return;
    if (e->enc) { (*e->enc)->Uninitialize(e->enc); WelsDestroySVCEncoder(e->enc); }
    free(e->yuv); free(e->out); free(e);
}

/* ===================================================================== decoder */
typedef struct {
    ISVCDecoder *dec;
    uint8_t *rgb;
    size_t cap;
} JDec;

EXPORT void *jc_dec_new(void)
{
    JDec *d = (JDec *)calloc(1, sizeof(JDec));
    if (!d) return NULL;
    if (WelsCreateDecoder(&d->dec) != 0 || !d->dec) { free(d); return NULL; }
    SDecodingParam p;
    memset(&p, 0, sizeof(p));
    p.sVideoProperty.eVideoBsType = VIDEO_BITSTREAM_AVC;
    p.eEcActiveIdc = ERROR_CON_SLICE_COPY;
    {
        int quiet = WELS_LOG_QUIET;
        (*d->dec)->SetOption(d->dec, DECODER_OPTION_TRACE_LEVEL, &quiet);
    }
    if ((*d->dec)->Initialize(d->dec, &p) != 0) { WelsDestroyDecoder(d->dec); free(d); return NULL; }
    return d;
}

/* returns 1 = picture in *out (BGRA, stride w*4), 0 = no picture yet, <0 = error (ask for key frame) */
EXPORT int jc_dec_frame(void *handle, const uint8_t *data, int len, uint8_t **out, int *w, int *h)
{
    JDec *d = (JDec *)handle;
    uint8_t *dst[3] = {0, 0, 0};
    SBufferInfo info;
    memset(&info, 0, sizeof(info));
    DECODING_STATE st = (*d->dec)->DecodeFrameNoDelay(d->dec, data, len, dst, &info);
    if (info.iBufferStatus != 1 && st == dsErrorFree) {
        /* Main profile (CABAC) keeps a picture in the re-order buffer: we never use
           B-frames, so take it out immediately for zero added latency */
        memset(&info, 0, sizeof(info));
        st = (*d->dec)->FlushFrame(d->dec, dst, &info);
    }
    if (st != dsErrorFree && info.iBufferStatus != 1) return -1;
    if (info.iBufferStatus != 1) return 0;
    int W = info.UsrData.sSystemBuffer.iWidth, H = info.UsrData.sSystemBuffer.iHeight;
    size_t need = (size_t)W * H * 4;
    if (need > d->cap) {
        free(d->rgb);
        d->rgb = (uint8_t *)malloc(need);
        if (!d->rgb) { d->cap = 0; return -1; }
        d->cap = need;
    }
    i420_to_bgra(dst[0], info.UsrData.sSystemBuffer.iStride[0], dst[1], dst[2],
                 info.UsrData.sSystemBuffer.iStride[1], d->rgb, W, H);
    *out = d->rgb; *w = W; *h = H;
    return st == dsErrorFree ? 1 : 2;     /* 2 = picture but stream had errors */
}

EXPORT void jc_dec_free(void *handle)
{
    JDec *d = (JDec *)handle;
    if (!d) return;
    if (d->dec) { (*d->dec)->Uninitialize(d->dec); WelsDestroyDecoder(d->dec); }
    free(d->rgb); free(d);
}

/* ===================================================================== Windows capture */
#ifdef _WIN32
#define COBJMACROS
#define INITGUID
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>

typedef struct {
    ID3D11Device *dev;
    ID3D11DeviceContext *ctx;
    IDXGIOutputDuplication *dup;
    ID3D11Texture2D *staging;
    int w, h, left, top;
    uint8_t *buf;
    int have;
} JCap;

static void cap_release(JCap *c)
{
    if (c->staging) { ID3D11Texture2D_Release(c->staging); c->staging = NULL; }
    if (c->dup) { IDXGIOutputDuplication_Release(c->dup); c->dup = NULL; }
    if (c->ctx) { ID3D11DeviceContext_Release(c->ctx); c->ctx = NULL; }
    if (c->dev) { ID3D11Device_Release(c->dev); c->dev = NULL; }
}

static int cap_open(JCap *c)
{
    HRESULT hr = D3D11CreateDevice(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0, NULL, 0,
                                   D3D11_SDK_VERSION, &c->dev, NULL, &c->ctx);
    if (FAILED(hr)) return -1;
    IDXGIDevice *dxdev = NULL; IDXGIAdapter *adapter = NULL; IDXGIOutput *output = NULL;
    IDXGIOutput1 *out1 = NULL;
    int ok = -1;
    if (FAILED(ID3D11Device_QueryInterface(c->dev, &IID_IDXGIDevice, (void **)&dxdev))) goto done;
    if (FAILED(IDXGIDevice_GetAdapter(dxdev, &adapter))) goto done;
    /* find the primary output (the one at 0,0) */
    for (UINT i = 0; IDXGIAdapter_EnumOutputs(adapter, i, &output) != DXGI_ERROR_NOT_FOUND; i++) {
        DXGI_OUTPUT_DESC od;
        IDXGIOutput_GetDesc(output, &od);
        if (od.DesktopCoordinates.left == 0 && od.DesktopCoordinates.top == 0) {
            c->left = od.DesktopCoordinates.left; c->top = od.DesktopCoordinates.top;
            c->w = od.DesktopCoordinates.right - od.DesktopCoordinates.left;
            c->h = od.DesktopCoordinates.bottom - od.DesktopCoordinates.top;
            break;
        }
        IDXGIOutput_Release(output); output = NULL;
    }
    if (!output) goto done;
    if (FAILED(IDXGIOutput_QueryInterface(output, &IID_IDXGIOutput1, (void **)&out1))) goto done;
    if (FAILED(IDXGIOutput1_DuplicateOutput(out1, (IUnknown *)c->dev, &c->dup))) goto done;
    D3D11_TEXTURE2D_DESC td;
    memset(&td, 0, sizeof(td));
    td.Width = c->w; td.Height = c->h; td.MipLevels = 1; td.ArraySize = 1;
    td.Format = DXGI_FORMAT_B8G8R8A8_UNORM; td.SampleDesc.Count = 1;
    td.Usage = D3D11_USAGE_STAGING; td.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    if (FAILED(ID3D11Device_CreateTexture2D(c->dev, &td, NULL, &c->staging))) goto done;
    if (!c->buf) c->buf = (uint8_t *)malloc((size_t)c->w * c->h * 4);
    ok = 0;
done:
    if (out1) IDXGIOutput1_Release(out1);
    if (output) IDXGIOutput_Release(output);
    if (adapter) IDXGIAdapter_Release(adapter);
    if (dxdev) IDXGIDevice_Release(dxdev);
    if (ok != 0) cap_release(c);
    return ok;
}

EXPORT void *jc_cap_new(int *w, int *h, int *left, int *top)
{
    JCap *c = (JCap *)calloc(1, sizeof(JCap));
    if (!c) return NULL;
    if (cap_open(c) != 0) { free(c->buf); free(c); return NULL; }
    *w = c->w; *h = c->h; *left = c->left; *top = c->top;
    return c;
}

/* 1 = new frame in *out (stride w*4), 0 = nothing new (or last frame if force), -1 = error */
EXPORT int jc_cap_grab(void *handle, int timeout_ms, int force, uint8_t **out)
{
    JCap *c = (JCap *)handle;
    if (!c->dup) {
        int w = c->w, h = c->h;
        if (cap_open(c) != 0) return -1;
        if (c->w != w || c->h != h) return -1;       /* resolution changed: caller recreates */
    }
    DXGI_OUTDUPL_FRAME_INFO fi;
    IDXGIResource *res = NULL;
    HRESULT hr = IDXGIOutputDuplication_AcquireNextFrame(c->dup, timeout_ms, &fi, &res);
    if (hr == DXGI_ERROR_WAIT_TIMEOUT) {
        if (force && c->have) { *out = c->buf; return 1; }
        return 0;
    }
    if (FAILED(hr)) {             /* e.g. access lost on desktop switch (UAC, lock screen) */
        cap_release(c);
        return force && c->have ? (*out = c->buf, 1) : 0;
    }
    int got = 0;
    if (fi.LastPresentTime.QuadPart != 0 || !c->have) {
        ID3D11Texture2D *tex = NULL;
        if (SUCCEEDED(IDXGIResource_QueryInterface(res, &IID_ID3D11Texture2D, (void **)&tex))) {
            ID3D11DeviceContext_CopyResource(c->ctx, (ID3D11Resource *)c->staging, (ID3D11Resource *)tex);
            ID3D11Texture2D_Release(tex);
            D3D11_MAPPED_SUBRESOURCE m;
            if (SUCCEEDED(ID3D11DeviceContext_Map(c->ctx, (ID3D11Resource *)c->staging, 0, D3D11_MAP_READ, 0, &m))) {
                for (int j = 0; j < c->h; j++)
                    memcpy(c->buf + (size_t)j * c->w * 4, (uint8_t *)m.pData + (size_t)j * m.RowPitch, (size_t)c->w * 4);
                ID3D11DeviceContext_Unmap(c->ctx, (ID3D11Resource *)c->staging, 0);
                c->have = 1;
                got = 1;
            }
        }
    }
    IDXGIResource_Release(res);
    IDXGIOutputDuplication_ReleaseFrame(c->dup);
    if (got || (force && c->have)) { *out = c->buf; return 1; }
    return 0;
}

EXPORT void jc_cap_free(void *handle)
{
    JCap *c = (JCap *)handle;
    if (!c) return;
    cap_release(c);
    free(c->buf);
    free(c);
}
#endif
