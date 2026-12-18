# zpaq-based backup software for rsync.net
---

### Design: 
 - Intended for `rsync.net`, but config file for using with other non-interactive SSH servers
 - Incremental / differential backup by default, with layer timestamps 
 - Simple web-based interface with basic filesystem statistics
 - Single file and directory
 - (ZFS only) separate menu for browsing zfs snapshots via hidden `.zfs` dir (like on `rsync.net`)
 - Syncs `.ssh` folder for easy local configuration of server, adding / removing SSH keys, editing `known_hosts`, etc.

### Constraints:
 - English-only, UTF-8 character set
 - All-local except for `.zpaq` archive file(s) and any sync artifacts

### Resources:
 - ZpaqFranz [ Perhaps most updated fork of Zpaq ]: `https://github.com/fcorbelli/zpaqfranz.git`
 - rizpaq [ python-based config / management UI ]: `https://github.com/AmbaRu/rizpaq`
 - ZpaqTreeView [ Python-based single-file restoration TUI ]: `https://github.com/EpicGazel/ZpaqTreeView.git`
 - PyZpaq [ python bindings ]: `https://github.com/CPB9/pyzpaq.git`
 - zpaqfuse [ read-only FUSE mounter ]: `https://github.com/dannyboy76705/zpaqfuse.git`
<!-- zpaqgui [ ancient Java GUI ]: `https://github.com/thometal/zpaqgui.git` -->
<!-- PowerExplorer [ swiss-army-knife file opener for Android ]: `https://github.com/PowerExplorer/PowerFileExplorer.git` -->