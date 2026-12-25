// PushGuard: keeps the engine from crashing while a rotating door pushes a character. See PushGuard.cpp.
#ifndef __PUSH_GUARD_H__
#define __PUSH_GUARD_H__

#include "ltbasetypes.h"

extern bool g_pushGuard;                        // bots.cfg: pushguard (default 1)

// Call before every RotateObject of a world model (MoveObject needs none).
void PushGuard_Before(HOBJECT hPusher);

// for a diagnostic build only: called before and after the guard's work
extern void (*g_pushGuardWatch)(bool after, HOBJECT hPusher, HOBJECT* pSolids, int nSolids);

#endif
