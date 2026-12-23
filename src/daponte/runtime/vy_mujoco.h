// vy_mujoco.h: the MuJoCo calls the simulation worker of the evaluator written in Da Ponte (compiler/src/simwork.dp)
// makes, so a simulated run agrees with the Python evaluator's (which steps the same MuJoCo through its Python
// bindings) to the last digit. `daponte setup mujoco` places the MuJoCo library the Python package ships and its
// headers. One model and its data are open at a time; each function takes and gives plain numbers, text and
// arrays, which Da Ponte's C calls understand (vy_ffi.hpp).
//
//   vy_mj_load(path, &error)   compile the MJCF file and make its data: 0, or 1 and MuJoCo's message
//   vy_mj_set(which, i, v)     qpos[i] (which 0) or ctrl[i] (which 1) = v
//   vy_mj_step(forward_only)   mj_step, or mj_forward when forward_only is 1
//   vy_mj_site(name)           the id of a site, -1 when there is none
//   vy_mj_state(site, &out)    the site's position, then ncon, nq, qpos..., nu, actuator_force...
//   vy_mj_contact(&g1, &g2)    the first contact's two geom names ("?" for an unnamed one); its value is ncon
//   vy_mj_version(&out)        mj_versionString()
//   vy_mj_feet(names, &out)    the model's total mass, then for each name (separated by spaces) the normal force of
//                              the contacts whose geoms include NAME_foot, summed in contact order (kin.settle)
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mujoco/mujoco.h>

static mjModel* vy_mj_model = nullptr;
static mjData* vy_mj_data = nullptr;

static inline char* vy_mj_copy(const char* s) {
    size_t n = std::strlen(s);
    char* out = (char*)std::malloc(n + 1);
    std::memcpy(out, s, n + 1);
    return out;
}

static inline int64_t vy_mj_load(const char* path, char** error) {
    char message[1000] = "";
    if (vy_mj_data) mj_deleteData(vy_mj_data);
    if (vy_mj_model) mj_deleteModel(vy_mj_model);
    vy_mj_data = nullptr;
    vy_mj_model = mj_loadXML(path, nullptr, message, (int)sizeof(message));
    if (!vy_mj_model) {
        *error = vy_mj_copy(message);
        return 1;
    }
    vy_mj_data = mj_makeData(vy_mj_model);
    *error = vy_mj_copy("");
    return 0;
}

static inline int64_t vy_mj_set(int64_t which, int64_t i, double v) {
    if (which == 0) vy_mj_data->qpos[i] = v;
    else vy_mj_data->ctrl[i] = v;
    return 0;
}

static inline int64_t vy_mj_step(int64_t forward_only) {
    if (forward_only) mj_forward(vy_mj_model, vy_mj_data);
    else mj_step(vy_mj_model, vy_mj_data);
    return 0;
}

static inline int64_t vy_mj_site(const char* name) { return mj_name2id(vy_mj_model, mjOBJ_SITE, name); }

static inline int64_t vy_mj_state(int64_t site, double** out, size_t* nout) {
    size_t nq = (size_t)vy_mj_model->nq, nu = (size_t)vy_mj_model->nu;
    *nout = 3 + 1 + 1 + nq + 1 + nu;
    *out = (double*)std::malloc(*nout * sizeof(double));
    double* o = *out;
    for (int k = 0; k < 3; ++k) *o++ = site >= 0 ? vy_mj_data->site_xpos[3 * site + k] : 0.0;
    *o++ = (double)vy_mj_data->ncon;
    *o++ = (double)nq;
    for (size_t k = 0; k < nq; ++k) *o++ = vy_mj_data->qpos[k];
    *o++ = (double)nu;
    for (size_t k = 0; k < nu; ++k) *o++ = vy_mj_data->actuator_force[k];
    return 0;
}

static inline int64_t vy_mj_contact(char** g1, char** g2) {
    if (vy_mj_data->ncon <= 0) {
        *g1 = vy_mj_copy("");
        *g2 = vy_mj_copy("");
        return 0;
    }
    const char* a = mj_id2name(vy_mj_model, mjOBJ_GEOM, vy_mj_data->contact[0].geom[0]);
    const char* b = mj_id2name(vy_mj_model, mjOBJ_GEOM, vy_mj_data->contact[0].geom[1]);
    *g1 = vy_mj_copy(a && *a ? a : "?");
    *g2 = vy_mj_copy(b && *b ? b : "?");
    return vy_mj_data->ncon;
}

static inline int64_t vy_mj_version(char** out) {
    *out = vy_mj_copy(mj_versionString());
    return 0;
}

static inline int64_t vy_mj_feet(const char* names, double** out, size_t* nout) {
    // the names, each a foot geom's prefix
    char** feet = (char**)std::malloc((std::strlen(names) + 1) * sizeof(char*));
    size_t n = 0;
    char* copy = vy_mj_copy(names);
    for (char* w = std::strtok(copy, " "); w != nullptr; w = std::strtok(nullptr, " ")) feet[n++] = w;
    *nout = 1 + n;
    *out = (double*)std::malloc(*nout * sizeof(double));
    double total = 0.0;
    for (int b = 0; b < vy_mj_model->nbody; ++b) total += vy_mj_model->body_mass[b];
    (*out)[0] = total;
    for (size_t k = 0; k < n; ++k) (*out)[1 + k] = 0.0;
    mjtNum f6[6];
    for (int i = 0; i < vy_mj_data->ncon; ++i) {
        const mjContact* c = &vy_mj_data->contact[i];
        long found = -1;
        for (int side = 0; side < 2 && found < 0; ++side) {
            const char* g = mj_id2name(vy_mj_model, mjOBJ_GEOM, c->geom[side]);
            if (g == nullptr) continue;
            size_t len = std::strlen(g);
            if (len < 5 || std::strcmp(g + len - 5, "_foot") != 0) continue;
            for (size_t k = 0; k < n && found < 0; ++k)
                if (std::strlen(feet[k]) == len - 5 && std::strncmp(g, feet[k], len - 5) == 0) found = (long)k;
        }
        if (found < 0) continue;
        mj_contactForce(vy_mj_model, vy_mj_data, i, f6);
        (*out)[1 + found] += f6[0];
    }
    return (int64_t)n;
}
