// avp2bots: no MSP 1.1 support in this build (see PhNet.h).
#ifndef PHNET_STUB_INCLUDED
#define PHNET_STUB_INCLUDED
#include "stdafx.h"
#include "PhNet.h"
#include "BotMgr.h"

void PhNet_Install()
{
#ifdef PRIMAL_HUNT
    BotMgr_Log("PHNET not in this build: clients with the MSP 1.1 patch cannot join (clients without that patch can)");
#endif
}

bool PhNet_Active()
{
    return false;
}

bool PhNet_DecodeClientData(uint8*, uint32)
{
    return false;
}
#endif
