"""Conservative FR/LG autosave exclusion. No emulator writes or inputs.
The map IDs come from the bundled MapFRLG enum. Link flags are from the
bundled FR/LG symbols; unknown/read failures block automation, not gameplay.
"""
from cloud_save import CloudError

TRADE_WARNING = ('Automatic saving and cloud export are paused in trading/link areas. '
                 'Finish the trade, disconnect, and return to the Pokémon Center first floor '
                 'or another normal area before retrying.')


def check_location(location, known_maps, link_floors, remote_players, link_callback):
    """Pure decision used by live checks and tests."""
    if not isinstance(location, tuple) or len(location)!=2 or location not in known_maps:
        raise CloudError('Current game location could not be verified. Automatic saving is blocked; return to the overworld.')
    if location[0]==0 or location in link_floors or remote_players or link_callback:
        raise CloudError(TRADE_WARNING)


def read_link_status(read_symbol):
    """FRLG bool8/u8 flags are single bytes, not adjacent words.
    gLinkCallback is a 32-bit function pointer.
    Reference: pret/pokefirered src/link.c and src/main.c.
    """
    widths={"gReceivedRemoteLinkPlayers":1,"gLinkCallback":4,
            "sLinkOpen":1,"gLinkTransferringData":1}
    active={}
    for name,width in widths.items():
        raw=read_symbol(name,size=width)
        if len(raw)!=width:
            raise ValueError("Incomplete link status: "+name)
        active[name]=any(raw)
    return active


def ensure_no_trade(*, allow_title=False):
    from modules.context import context
    if getattr(context.gui, '_celio_session_active', False):
        raise CloudError('Celio trading is open. Finish and close the trading session before saving or syncing.')
    _check_live_link(allow_title=allow_title)

def ensure_owned_wireless_trade(owner):
    """Only the current wireless page may check its own idle game link.
    The ordinary save/cloud guard remains closed throughout the page lifetime.
    This is an internal UI ownership check, not a security boundary.
    """
    from modules.context import context
    gui=context.gui
    if (owner is None or not getattr(gui, '_celio_session_active', False)
            or getattr(gui, '_wireless_trade_owner', None) is not owner):
        raise CloudError('Wireless trading session ownership changed; reopen the trading page.')
    _check_live_link(allow_title=False)

def _check_live_link(*, allow_title=False):
    try:
        from modules.memory import get_game_state, GameState, get_save_block, read_symbol
        from modules.map_data import MapFRLG
        if allow_title and get_game_state() in (GameState.TITLE_SCREEN, GameState.MAIN_MENU):
            return
        # Read fresh live memory, rather than cached avatar data. The first
        # two location bytes in SaveBlock1 are map group and map number.
        raw=get_save_block(1,4,2)
        if len(raw)!=2:
            raise ValueError('Incomplete location status')
        active=read_link_status(read_symbol)
        known={m.value for m in MapFRLG}
        floors={m.value for m in MapFRLG if m.name.endswith('POKEMON_CENTER_2F')}
        try:
            check_location(tuple(raw),known,floors,
                           any(active[k] for k in active if k!="gLinkCallback"),
                           active["gLinkCallback"])
        except CloudError as exc:
            names=", ".join(k for k,v in active.items() if v) or "none"
            raise CloudError(f"{exc}\n\nMap: {tuple(raw)}. Active link indicators: {names}.") from exc
    except CloudError:
        raise
    except Exception as e:
        raise CloudError('Could not verify that trading is inactive. Automatic saving and cloud export are blocked.') from e
