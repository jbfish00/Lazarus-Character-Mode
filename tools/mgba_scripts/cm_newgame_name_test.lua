-- Live test (2026-12-26): the small figure on "Your name?". In the professor's speech of a NEW game the old save is still in memory, so
-- the character of the old save must not show there; on any other naming screen of the player's he must.
-- The CPU is put on DoNamingScreen's entry with the arguments of the speech's own call (0x0817173E) and the return callback of
-- the case; from there the game runs by itself. At the call that asks for the figure's graphics info the answer is read.
-- Env: CM_CHAR (0 = Character Mode off), CM_BACK = speech | field, CM_WANT = hero | character, CM_SHOT = a png,
--      CM_INFOS = the walking table of the build (OW_INFO_TABLE), CM_HEROES = the game's own info table
local H = dofile("tools/mgba_scripts/harness.lua")
local CHAR, SPEECH, WANT = tonumber(os.getenv("CM_CHAR")), os.getenv("CM_BACK") == "speech", os.getenv("CM_WANT")
local HOOK, DO_NAMING = 0x080007B0, 0x08186BC8
local BACK = SPEECH and emu:read32(0x08171758) or 0x08000685
local REGS = { "r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11", "r12", "sp", "lr", "cpsr" }
local started, saved = false, nil
emu:setBreakpoint(function()
    if saved then                       -- back from DoNamingScreen: the main loop goes on as if nothing had been
        for _, r in ipairs(REGS) do emu:writeRegister(r, saved[r]) end
        saved = nil
    end
    if started or H.frame() < 30 then return end
    started, saved = true, {}
    for _, r in ipairs(REGS) do saved[r] = emu:readRegister(r) end
    local a = H.flagAddr(0x2B0); local bit = 1 << (0x2B0 % 8)
    emu:write8(a, CHAR > 0 and (emu:read8(a) | bit) or (emu:read8(a) & (0xFF ~ bit)))
    H.varSet(0x40E0, CHAR)
    local sp = emu:readRegister("sp") - 8
    emu:write32(sp, 1); emu:write32(sp + 4, BACK)
    emu:writeRegister("sp", sp)
    for r, v in pairs({ r0 = 0, r1 = emu:read32(H.gSaveBlock2Ptr), r2 = 0, r3 = 0 }) do emu:writeRegister(r, v) end
    emu:writeRegister("lr", HOOK | 1)
    emu:writeRegister("pc", DO_NAMING)
end, HOOK)
local ASK, answer = 0x08115C2A, {}       -- CreateObjectGraphicsSprite's `bl GetObjectEventGraphicsInfo`, only the figure's on this screen
emu:setBreakpoint(function() if started and not saved then answer[#answer + 1] = emu:readRegister("r0") end end, ASK + 4)
H.onFrame(function(f)
    if f < 300 then return end
    if os.getenv("CM_SHOT") then emu:screenshot(os.getenv("CM_SHOT")) end
    local hero, his = emu:read32(tonumber(os.getenv("CM_HEROES"))), emu:read32(tonumber(os.getenv("CM_INFOS")) + 4 * math.max(CHAR - 1, 0))
    H.assertEq("figures asked for", #answer, 1)
    H.assertEq("the figure's graphics info", answer[1] or 0, WANT == "hero" and hero or his)
    H.assertEq("the character has one of his own", his ~= 0 and his ~= hero, true)
    H.finish()
end)
