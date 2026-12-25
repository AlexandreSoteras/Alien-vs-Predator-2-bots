#ifndef FIRST_WORLD_H
#define FIRST_WORLD_H

// Holds AvP2Serv.exe's engine lock while the first world loads (hook 'firstworld', MultiplayerMgr::ServerAppMessageFn).
//
// The server program updates the engine on its own thread, under a critical section. Its window thread takes the same
// lock for every command it sends to the game, except the first one, SERVERSHELL_INIT, which loads the first world: the
// two threads were then inside server.dll at once, which crashed or hung the server now and then (stock bug).
class FirstWorldLock
{
public:
    FirstWorldLock();
    ~FirstWorldLock();
private:
    void* m_cs;   // the program's CRITICAL_SECTION, 0 = not found: loads as before
    FirstWorldLock(const FirstWorldLock&);
    FirstWorldLock& operator=(const FirstWorldLock&);
};

#endif
