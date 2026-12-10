//go:build windows

package main

import (
	_ "embed"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"time"
	"unsafe"
)

//go:embed engine.exe
var engine []byte
var u = syscall.NewLazyDLL("user32.dll")
var k = syscall.NewLazyDLL("kernel32.dll")
var g = syscall.NewLazyDLL("gdi32.dll")
var cc = syscall.NewLazyDLL("comctl32.dll")

func call(d *syscall.LazyDLL, n string, a ...any) uintptr {
	args := make([]uintptr, len(a))
	for i, v := range a {
		switch x := v.(type) {
		case uintptr:
			args[i] = x
		case int:
			args[i] = uintptr(x)
		case uint32:
			args[i] = uintptr(x)
		case *uint16:
			args[i] = uintptr(unsafe.Pointer(x))
		case unsafe.Pointer:
			args[i] = uintptr(x)
		default:
			panic(fmt.Sprintf("unsupported Win32 argument %T", v))
		}
	}
	r, _, _ := d.NewProc(n).Call(args...)
	runtime.KeepAlive(a)
	return r
}
func str(s string) *uint16                { p, _ := syscall.UTF16PtrFromString(s); return p }
func ptr(p unsafe.Pointer) unsafe.Pointer { return p }
func set(h uintptr, s string)             { call(u, "SetWindowTextW", h, str(s)) }

type point struct{ X, Y int32 }
type rect struct{ L, T, R, B int32 }
type msg struct {
	H       uintptr
	M       uint32
	W, L    uintptr
	Time    uint32
	Pt      point
	Private uint32
}
type wndclass struct {
	Size, Style                                           uint32
	Proc                                                  uintptr
	Cls, Wnd                                              int32
	Instance, Icon, Cursor, Background, Menu, Name, Small uintptr
}
type initcc struct{ Size, Flags uint32 }
type splash struct {
	hwnd, heading, detail, elapsed, bar uintptr
	fonts                               []uintptr
	start                               time.Time
	lastSecond                          int
}

func wndproc(h uintptr, m uint32, w, l uintptr) uintptr {
	if m == 0x10 {
		return 0
	}
	return call(u, "DefWindowProcW", h, uintptr(m), w, l)
}
func message(text string) {
	call(u, "MessageBoxW", 0, str(text), str("PugN Encounter Tools Setup"), 0x10|0x10000)
}
func (s *splash) open() error {
	// DPI awareness before creating a window. Use work area and cap size on small displays.
	if p := u.NewProc("SetProcessDPIAware"); p.Find() == nil {
		p.Call()
	}
	inst := call(k, "GetModuleHandleW", 0)
	icon := call(u, "LoadImageW", inst, 1, 1, 64, 64, 0)
	small := call(u, "LoadImageW", inst, 1, 1, 32, 32, 0)
	cls := "PokeBotTurboUpdateSplash246"
	clsPtr := str(cls)
	wc := wndclass{Size: uint32(unsafe.Sizeof(wndclass{})), Proc: syscall.NewCallback(wndproc), Instance: inst, Icon: icon, Small: small, Cursor: call(u, "LoadCursorW", 0, 32512), Background: 6, Name: uintptr(unsafe.Pointer(clsPtr))}
	registered := call(u, "RegisterClassExW", ptr(unsafe.Pointer(&wc)))
	runtime.KeepAlive(clsPtr)
	if registered == 0 {
		return fmt.Errorf("Could not register update window")
	}
	var a rect
	call(u, "SystemParametersInfoW", 0x30, 0, ptr(unsafe.Pointer(&a)), 0)
	if a.R <= a.L || a.B <= a.T {
		a = rect{0, 0, 800, 600}
	}
	dpi := uint32(96)
	if p := u.NewProc("GetDpiForSystem"); p.Find() == nil {
		r, _, _ := p.Call()
		if r > 0 {
			dpi = uint32(r)
		}
	}
	scale := float64(dpi) / 96
	if scale < 1 {
		scale = 1
	}
	if max := float64(a.R-a.L-20) / 500; scale > max {
		scale = max
	}
	if max := float64(a.B-a.T-25) / 300; scale > max {
		scale = max
	}
	if scale < 0.6 {
		scale = 0.6
	}
	px := func(n int) uintptr { return uintptr(int(float64(n) * scale)) }
	width, height := int32(px(500)), int32(px(284))
	x, y := a.L+(a.R-a.L-width)/2, a.T+(a.B-a.T-height)/2
	h := call(u, "CreateWindowExW", 0, str(cls), str("PugN Encounter Tools — Setup"), 0x00C00000|0x00080000, uintptr(x), uintptr(y), uintptr(width), uintptr(height), 0, 0, inst, 0)
	if h == 0 {
		return fmt.Errorf("Could not open update window")
	}
	s.hwnd = h
	s.start = time.Now()
	child := func(class, text string, style uintptr, x, y, w, hgt int) uintptr {
		return call(u, "CreateWindowExW", 0, str(class), str(text), 0x50000000|style, px(x), px(y), px(w), px(hgt), h, 0, inst, 0)
	}
	font := func(size, weight int) uintptr {
		f := call(g, "CreateFontW", uintptr(-int(px(size))), 0, 0, 0, uintptr(weight), 0, 0, 0, 1, 0, 0, 5, 0, str("Segoe UI"))
		s.fonts = append(s.fonts, f)
		return f
	}
	regular, bold := font(15, 400), font(21, 600)
	apply := func(hwnd, f uintptr) { call(u, "SendMessageW", hwnd, 0x30, f, 1) }
	ico := child("STATIC", "", 3, 18, 18, 72, 72)
	call(u, "SendMessageW", ico, 0x170, icon, 0)
	brand := child("STATIC", "PugN Encounter Tools", 0, 100, 19, 360, 30)
	apply(brand, bold)
	s.heading = child("STATIC", "Preparing verified update…", 0, 100, 53, 365, 33)
	apply(s.heading, regular)
	s.detail = child("STATIC", "Your update is being prepared. Your saved games and profiles will be protected.", 0, 20, 96, 445, 55)
	apply(s.detail, regular)
	init := initcc{8, 0x20}
	call(cc, "InitCommonControlsEx", ptr(unsafe.Pointer(&init)))
	s.bar = child("msctls_progress32", "", 8, 20, 155, 445, 18)
	if s.bar != 0 {
		call(u, "SendMessageW", s.bar, 0x40A, 1, 40)
	}
	s.elapsed = child("STATIC", "Elapsed: 00:00  •  Please keep the game closed", 0, 20, 190, 445, 30)
	apply(s.elapsed, regular)
	call(u, "ShowWindow", h, 5)
	call(u, "UpdateWindow", h)
	return nil
}
func (s *splash) pump() {
	var m msg
	for call(u, "PeekMessageW", ptr(unsafe.Pointer(&m)), 0, 0, 0, 1) != 0 {
		call(u, "TranslateMessage", ptr(unsafe.Pointer(&m)))
		call(u, "DispatchMessageW", ptr(unsafe.Pointer(&m)))
	}
	d := int(time.Since(s.start).Seconds())
	if d != s.lastSecond {
		s.lastSecond = d
		set(s.elapsed, fmt.Sprintf("Elapsed: %02d:%02d  •  Update in progress", d/60, d%60))
	}
}
func (s *splash) close() {
	if s.hwnd != 0 {
		call(u, "DestroyWindow", s.hwnd)
	}
	for _, f := range s.fonts {
		call(g, "DeleteObject", f)
	}
}
func run() error {
	self, e := os.Executable()
	if e != nil {
		return e
	}

	dir, e := os.MkdirTemp("", "PBTurbo-SetupEngine-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(dir)
	local := os.Getenv("LOCALAPPDATA")
	ready := filepath.Join(dir, "ready.txt")
	status := filepath.Join(dir, "setup-status.txt")
	child := filepath.Join(dir, "SetupEngine.exe")
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	s := splash{}
	if e = s.open(); e != nil {
		return e
	}
	defer s.close()
	type outcome struct {
		r release
		e error
	}
	staged := make(chan outcome, 1)
	go func() { r, e := stage(self, child, engine); staged <- outcome{r, e} }()
	var r release
stageLoop:
	for {
		select {
		case o := <-staged:
			if o.e != nil {
				return o.e
			}
			r = o.r
			break stageLoop
		default:
			s.pump()
			time.Sleep(40 * time.Millisecond)
		}
	}
	set(s.heading, "Setting up version "+r.Version+"…")
	set(s.detail, "Setup will prepare dependencies and preserve existing saves. Confirm Install if a choice appears; PokeBot will reopen automatically.")
	c := exec.Command(child, os.Args[1:]...)
	c.Dir = dir
	c.Env = append(os.Environ(), "PBTURBO_SPLASH_READY="+ready, "PBTURBO_SETUP_STATUS="+status)
	if e = c.Start(); e != nil {
		return e
	}
	done := make(chan error, 1)
	go func() { done <- c.Wait() }()
	lastStatus := ""
waitLoop:
	for {
		select {
		case e = <-done:
			break waitLoop
		default:
			if b, err := os.ReadFile(status); err == nil && len(b) > 0 && len(b) < 500 && string(b) != lastStatus {
				lastStatus = string(b)
				set(s.detail, lastStatus)
			}
			s.pump()
			time.Sleep(60 * time.Millisecond)
		}
	}
	if e != nil {
		if x, ok := e.(*exec.ExitError); ok && x.ExitCode() == 20 {
			return nil
		}
		return fmt.Errorf("Setup did not complete: %w. See the installer message or update-status.txt.", e)
	}
	installed, e := installedVersion(local)
	if e != nil || installed.Version != r.Version {
		return fmt.Errorf("The update was not confirmed installed. Your previous installation or its backup remains available. Check the Setup message and update-status.txt before retrying.")
	}
	set(s.heading, "Installation complete • Starting application…")
	set(s.detail, "Version "+r.Version+" is installed. Follow the first-time setup or application window if prompted.")
	deadline := time.Now().Add(25 * time.Second)
	for time.Now().Before(deadline) {
		s.pump()
		if b, e := os.ReadFile(ready); e == nil && string(b) == r.Version {
			return nil
		}
		time.Sleep(100 * time.Millisecond)
	}
	set(s.heading, "Installation complete")
	call(u, "SendMessageW", s.bar, 0x40A, 0, 0)
	call(u, "SendMessageW", s.bar, 0x402, 100, 0)
	set(s.detail, "The application has been asked to reopen. If its window does not appear, open the desktop shortcut.")
	deadline = time.Now().Add(4 * time.Second)
	for time.Now().Before(deadline) {
		s.pump()
		time.Sleep(60 * time.Millisecond)
	}
	return nil
}
func main() {
	if e := run(); e != nil {
		message(e.Error())
		os.Exit(1)
	}
}
