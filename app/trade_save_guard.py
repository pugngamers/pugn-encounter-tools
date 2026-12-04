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


def ensure_no_trade(*, allow_title=False):
    from modules.context import context
    if getattr(context.gui, '_celio_session_active', False):
        raise CloudError('Celio trading is open. Finish and close the trading session before saving or syncing.')
    try:
        from modules.memory import get_game_state, GameState, get_save_block, read_symbol
        from modules.map_data import MapFRLG
        if allow_title and get_game_state() in (GameState.TITLE_SCREEN, GameState.MAIN_MENU):
            return
        # Read fresh live memory, rather than cached avatar data. The first
        # two location bytes in SaveBlock1 are map group and map number.
        raw=get_save_block(1,4,2)
        remote=read_symbol('gReceivedRemoteLinkPlayers')
        callback=read_symbol('gLinkCallback')
        cable_open=read_symbol('sLinkOpen')
        transferring=read_symbol('gLinkTransferringData')
        if len(raw)!=2 or len(remote)!=4 or len(callback)!=4 or len(cable_open)!=1 or len(transferring)!=4:
            raise ValueError('Incomplete location/link status')
        known={m.value for m in MapFRLG}
        floors={m.value for m in MapFRLG if m.name.endswith('POKEMON_CENTER_2F')}
        check_location(tuple(raw),known,floors,any(remote) or any(cable_open) or any(transferring),any(callback))
    except CloudError:
        raise
    except Exception as e:
        raise CloudError('Could not verify that trading is inactive. Automatic saving and cloud export are blocked.') from e
