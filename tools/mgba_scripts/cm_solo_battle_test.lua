-- Live layer: Solo Mode's battle lock (2026-12-05; src/solo_mode.c CM_CB2_InitBattle / CM_SoloFinishBattle).
-- From del_end.ss (free roam, 6,33 town; party [Popplio 728]) a Pikachu (species 25, its 100 raw bytes taken from
-- town015.ss, where it sits in slot 1: the struct is self-contained, encrypted by its own pid / ot id) is written into
-- slot 1, so the party is [Popplio, Pikachu]: two families. Character Mode is off. VAR_SOLO = SOLO (25 = Pikachu's
-- family, 0 = Solo off). The player walks wild_hunt.lua's route into grass until a wild battle starts, then runs.
--   SOLO=25: at the intro the battle party is [Pikachu] alone (count 1), the copy pointer is set, Pikachu is the mon sent
--            out; after the battle the party is [Popplio, Pikachu] again (same order) and the copy pointer is cleared.
--   SOLO=0:  control: the battle party is the whole party (count 2) and Popplio (slot 0) is sent out.
--   TWO=1:   1-vs-2 (2026-12-10; ruling 2026-12-08): BATTLE_TYPE_TWO_OPPONENTS is ORed into gBattleTypeFlags right
--            after CM_CB2_InitBattle's call of the engine's CB2_InitBattle (its first BL; the wrapper is read off the
--            hooked literal 0x080811B8) and cleared again at the end of that frame, so only Solo's decision sees two
--            trainers. With one family member the copy is still made (the SOLO=25 assertions); the CM_SOLO_OLD_TWO
--            build keeps the whole party there and FAILS them.
-- Env: SOLO, TWO, CM_EXPECT_CHECKS, CM_SHOT (png prefix).
local H = dofile("tools/mgba_scripts/harness.lua")
local FLAG_CM, VAR_SOLO, VAR_HI, VAR_LO = 0x2B0, 0x40E2, 0x40E3, 0x40E5
local SOLO = tonumber(os.getenv("SOLO") or "25")
local SHOT = os.getenv("CM_SHOT")
local D = dofile("tools/mgba_scripts/mon_decrypt.lua")
local EXPAND = 0x08088928
local INTROS = {[0x08575304] = true, [0x08575318] = true}
local GBATTLEMONS = 0x02000360
local PIKACHU = "88f27b1b6b49c93cbbd5d5d5d5d5d5d5d5d50202bbd5d5d5d5d5d500959b0000fabbb2279ebb5238e3897318c4bbe627cebb"
    .. "b227fda59a27e3bbb227e3bbb227e3bbb227e3e1372627e9951be3bbb2270000000005ff120012000b000a000e0009000c00"
local K = H.KEY
local introAt, inBattle, after, done = nil, nil, nil, false
local FLAGS, TWO_OPP, twoSet, twoCleared = 0x020002C0, 1 << 15, nil, false
if os.getenv("TWO") == "1" then
    local fn = emu:read32(0x080811B8) & ~1
    local at
    for a = fn, fn + 0x20, 2 do
        if (emu:read16(a) >> 11) == 0x1E and (emu:read16(a + 2) >> 11) == 0x1F then at = a + 4 break end
    end
    assert(at, "no BL in CM_CB2_InitBattle")
    H.log(string.format("TWO: CM_CB2_InitBattle %08X, flags set at %08X", fn, at))
    emu:setBreakpoint(function()
        if twoSet then return end
        twoSet = H.frame()
        emu:write32(FLAGS, emu:read32(FLAGS) | TWO_OPP)
    end, at)
    H.onFrame(function(f)
        if twoSet and not twoCleared and f >= twoSet then
            twoCleared = true
            emu:write32(FLAGS, emu:read32(FLAGS) & ~TWO_OPP)
            H.log(string.format("TWO: flag cleared, party count now %d", emu:read8(H.gPlayerPartyCount)))
        end
    end)
end

local function party()
    local t = {}
    for i = 0, 5 do t[#t + 1] = D.decode(H.gPlayerParty + i * 100).species end
    return t
end

emu:setBreakpoint(function()
    if introAt then return end
    if INTROS[emu:readRegister("r0")] then
        introAt = H.frame()
        H.clearInput()                       -- the walking route's remaining presses
        local p = party()
        inBattle = {count = emu:read8(H.gPlayerPartyCount), s0 = p[1], s1 = p[2],
                    ptr = (H.varGet(VAR_HI) << 16) | H.varGet(VAR_LO)}
        H.log(string.format("intro: battle party count=%d [%d,%d] copy=%08X", inBattle.count, p[1], p[2], inBattle.ptr))
    end
end, EXPAND)

H.onFrame(function(f)
    if f == 5 then
        assert(#PIKACHU == 200, "Pikachu fixture is " .. #PIKACHU .. " hex chars")
        for i = 0, 99 do emu:write8(H.gPlayerParty + 100 + i, tonumber(PIKACHU:sub(2 * i + 1, 2 * i + 2), 16)) end
        emu:write8(H.gPlayerPartyCount, 2)
        local a = H.flagAddr(FLAG_CM); emu:write8(a, emu:read8(a) & (0xFF ~ (1 << (FLAG_CM % 8))))
        H.varSet(VAR_SOLO, SOLO); H.varSet(VAR_HI, 0); H.varSet(VAR_LO, 0)
        local p = party()
        H.log(string.format("setup: solo=%d party count=%d [%d,%d]", SOLO, emu:read8(H.gPlayerPartyCount), p[1], p[2]))
        local seq = {}
        local function add(k, n) for _ = 1, n do seq[#seq + 1] = k end end
        add(K.DOWN, 3); add(K.LEFT, 4); add(K.DOWN, 2); add(K.LEFT, 6); add(K.DOWN, 3)
        for _ = 1, 40 do add(K.DOWN, 2); add(K.UP, 2); add(K.LEFT, 1); add(K.DOWN, 2); add(K.UP, 2); add(K.RIGHT, 1) end
        for _, k in ipairs(seq) do H.press(k, 16, 8) end
    end
    if introAt and f == introAt + 400 then
        inBattle.sent = emu:read16(GBATTLEMONS)
        H.log("sent out: species " .. inBattle.sent)
        if SHOT then emu:screenshot(SHOT .. "_battle.png") end
    end
    if introAt and SHOT and f == introAt + 560 then emu:screenshot(SHOT .. "_menu.png") end
    -- run: the action menu's Run is bottom-right; B clears text, the cycle repeats until the battle is over
    if introAt and f > introAt + 420 and f < introAt + 3000 and not after then
        local k = (f - introAt) % 120
        if k == 0 then H.press(K.RIGHT, 4) elseif k == 20 then H.press(K.DOWN, 4)
        elseif k == 40 then H.press(K.A, 4) elseif k == 80 then H.press(K.B, 4) end
    end
    if done then return end
    if (introAt and f == introAt + 3200) or f == 14000 then
        done = true
        local p = party()
        after = {count = emu:read8(H.gPlayerPartyCount), s0 = p[1], s1 = p[2], ptr = (H.varGet(VAR_HI) << 16) | H.varGet(VAR_LO)}
        H.log(string.format("after: party count=%d [%d,%d] copy=%08X", after.count, p[1], p[2], after.ptr))
        if SHOT then emu:screenshot(SHOT .. "_after.png") end
        H.assertTrue("a wild battle started (intro seen)", introAt ~= nil)
        if not introAt then H.finish() return end
        if SOLO ~= 0 then
            H.assertEq("battle party = the family only (count)", inBattle.count, 1)
            H.assertEq("battle party slot 0 is Pikachu", inBattle.s0, 25)
            H.assertTrue("the copy pointer is set during the battle", inBattle.ptr >= 0x02000000 and inBattle.ptr < 0x02040000)
            H.assertEq("the mon sent out is Pikachu", inBattle.sent, 25)
            H.assertEq("after: the whole party is back (count)", after.count, 2)
            H.assertTrue("after: same order [Popplio, Pikachu]", after.s0 == 728 and after.s1 == 25)
            H.assertEq("after: the copy pointer is cleared", after.ptr, 0)
        else
            H.assertEq("control: battle party = the whole party (count)", inBattle.count, 2)
            H.assertEq("control: Popplio (slot 0) is sent out", inBattle.sent, 728)
            H.assertTrue("control: after, [Popplio, Pikachu]", after.count == 2 and after.s0 == 728 and after.s1 == 25)
        end
        H.finish()
    end
end)
