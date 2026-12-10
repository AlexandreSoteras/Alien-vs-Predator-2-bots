// avp2bots: Primal Hunt's community Master Server Patch 1.1 clients.
//
// A server built from the 2002 source cannot accept Primal Hunt clients that run the community MSP 1.1. The build
// uses PhNetStub.cpp when there is no PhNet.cpp: the server runs and bots play, but only clients without that patch
// can join, and the server does not report itself to MSP 1.1 browsers.
#pragma once
#include "ltbasedefs.h"

void PhNet_Install();                               // once, after the first world started (Msp_LoadKey)
bool PhNet_Active();                                // MSP 1.1 clients can join
bool PhNet_DecodeClientData(uint8* d, uint32 len);  // MSP 1.1 client data -> MPClientData, in place; else false
