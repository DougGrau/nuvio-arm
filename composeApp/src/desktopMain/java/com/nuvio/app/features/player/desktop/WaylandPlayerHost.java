package com.nuvio.app.features.player.desktop;

import java.awt.AWTEvent;
import java.awt.Component;
import java.awt.EventQueue;
import java.awt.KeyboardFocusManager;
import java.awt.Point;
import java.awt.Toolkit;
import java.awt.Window;
import java.awt.event.*;
import java.beans.PropertyChangeListener;
import java.lang.reflect.*;
import java.util.IdentityHashMap;
import java.util.Map;
import javax.swing.SwingUtilities;

/** Adapts a visible player Canvas to the native Wayland surface of its containing window. */
public final class WaylandPlayerHost extends ComponentAdapter
        implements AWTEventListener, java.awt.KeyEventDispatcher, HierarchyListener, HierarchyBoundsListener {
    private static final Map<Component, WaylandPlayerHost> hosts = new IdentityHashMap<>();
    private static long nextToken = -1;

    private final Component canvas;
    private final long token;
    private final PropertyChangeListener scaleChanged = event -> syncGeometry();
    private Geometry last;
    private Window owner;
    private boolean inside;
    private boolean pointerHidden;
    private PlayerPointer pointer;
    private boolean pointerUnavailable;

    public static void onControlEvent(Component canvas, String event) {
        if (!selected()) return;
        if ("hideChrome".equals(event)) setPointerVisible(canvas, false);
        else if ("cursorActivity".equals(event) || "keepChromeVisible".equals(event)) setPointerVisible(canvas, true);
    }

    public static void setPointerVisible(Component canvas, boolean visible) {
        if (!EventQueue.isDispatchThread()) {
            EventQueue.invokeLater(() -> setPointerVisible(canvas, visible));
            return;
        }
        WaylandPlayerHost host = hosts.get(canvas);
        if (host != null) host.changePointer(visible);
    }

    private void changePointer(boolean visible) {
        if (pointerUnavailable || pointerHidden == !visible || last == null || owner == null) return;
        try {
            if (pointer == null) pointer = new PlayerPointer();
            boolean changed = pointer.change(owner, !visible, last.x, last.y, last.width, last.height,
                (int)last.bufferScale);
            pointerHidden = !visible && changed;
        } catch (ReflectiveOperationException error) {
            pointerUnavailable = true;
            System.getLogger(WaylandPlayerHost.class.getName()).log(System.Logger.Level.WARNING,
                "Could not update the Wayland player cursor", error);
        }
    }
    private int pressedButtons;
    private MouseWheelEvent previousWheel;
    private Point previousWheelPoint;

    private record Geometry(long display, long parent, int x, int y, int width, int height, double bufferScale) {}
    private record WaylandPeer(Field componentPeer, Method displayInstance, Method displayPointer,
                              Method awtLock, Method awtUnlock, Method surface, Method surfacePointer,
                              Method units, Method size, Method displayScale) {}

    private static class PeerAccess {
        static final WaylandPeer api = getApi();
        private static WaylandPeer getApi() {
            try {
                Class<?> display = Class.forName("sun.awt.wl.WLDisplay");
                Class<?> peer = Class.forName("sun.awt.wl.WLComponentPeer");
                Class<?> surface = Class.forName("sun.awt.wl.WLSurface");
                Class<?> toolkit = Class.forName("sun.awt.SunToolkit");
                Field componentPeer = Component.class.getDeclaredField("peer");
                componentPeer.setAccessible(true);
                Method displayScale = peer.getDeclaredMethod("getDisplayScale");
                displayScale.setAccessible(true);
                return new WaylandPeer(componentPeer, display.getMethod("getInstance"), display.getMethod("getDisplayPtr"),
                    toolkit.getMethod("awtLock"), toolkit.getMethod("awtUnlock"), peer.getMethod("getSurface"),
                    surface.getMethod("getWlSurfacePtr"), peer.getMethod("javaUnitsToSurfaceUnits", int.class),
                    peer.getMethod("javaUnitsToSurfaceSize", int.class), displayScale);
            } catch (ReflectiveOperationException ex) {
                throw new IllegalStateException("This JetBrains Runtime does not expose its Wayland display and surfaces",ex);
            }
        }
    }

    private static native void hostGeometry(long token, long display, long parent, int x, int y,
                                           int width, int height, double bufferScale);
    private static native void hostDetached(long token);
    private static native void hostPointer(long token, int kind, double x, double y, int button, int modifiersEx,
                                          double wheelRotations);
    private static native void hostKey(long token, int kind, int awtKeyCode, int unicode, int keyLocation, int modifiersEx);

    public static boolean selected() { return "WLToolkit".equals(System.getProperty("awt.toolkit.name")); }

    public static boolean isWindowFullscreen(Window window) {
        return selected() && window.getGraphicsConfiguration().getDevice().getFullScreenWindow()==window;
    }

    public static boolean applyWindowPlacement(Window window, androidx.compose.ui.window.WindowPlacement placement) {
        if (!selected()) return false;
        java.awt.GraphicsDevice device=window.getGraphicsConfiguration().getDevice();
        if (placement==androidx.compose.ui.window.WindowPlacement.Fullscreen) {
            if (device.getFullScreenWindow()!=window) device.setFullScreenWindow(window);
            return true;
        }
        if (device.getFullScreenWindow()==window) device.setFullScreenWindow(null);
        return false; // Apply Compose's ordinary maximized or floating placement.
    }

    public static Object selectRenderer(Object original) {
        return selected() ? new androidx.compose.ui.awt.RenderSettings.SwingGraphics() : original;
    }

    public static boolean initGtkEarly(NativePlayerBridge bridge) {
        return !selected() && bridge.initGtkEarly();
    }

    public static void preloadBridge() {
        if (!selected()) NativePlayerBridgeKt.preloadNativePlayerBridgeAsync();
    }

    public static long bind(Component component) {
        if (!EventQueue.isDispatchThread()) throw new IllegalStateException("The player view must attach on the AWT event thread");
        if (!component.isShowing()) throw new IllegalStateException("The Wayland player view is not showing");
        NativePlayerBridge.INSTANCE.ensureLoaded();
        WaylandPlayerHost host = hosts.get(component);
        if (host == null) {
            host = new WaylandPlayerHost(component);
            hosts.put(component, host);
            try {
                host.syncGeometry();
            } catch (RuntimeException | Error failure) {
                host.close();
                throw failure;
            }
        } else {
            host.syncGeometry();
        }
        if (host.last==null || host.last.parent==0) throw new IllegalStateException("The player window's Wayland surface is not mapped");
        return host.token;
    }

    private WaylandPlayerHost(Component canvas) {
        this.canvas = canvas;
        token = nextToken--;
        canvas.addComponentListener(this);
        canvas.addHierarchyListener(this);
        canvas.addHierarchyBoundsListener(this);
        canvas.addPropertyChangeListener("graphicsConfiguration",scaleChanged);
        Toolkit.getDefaultToolkit().addAWTEventListener(this,
            AWTEvent.MOUSE_EVENT_MASK | AWTEvent.MOUSE_MOTION_EVENT_MASK | AWTEvent.MOUSE_WHEEL_EVENT_MASK);
        KeyboardFocusManager.getCurrentKeyboardFocusManager().addKeyEventDispatcher(this);
    }

    private void close() {
        if (hosts.remove(canvas) == null) return;
        changePointer(true);
        canvas.removeComponentListener(this);
        canvas.removeHierarchyListener(this);
        canvas.removeHierarchyBoundsListener(this);
        canvas.removePropertyChangeListener("graphicsConfiguration",scaleChanged);
        if(owner != null) owner.removePropertyChangeListener("graphicsConfiguration",scaleChanged);
        Toolkit.getDefaultToolkit().removeAWTEventListener(this);
        KeyboardFocusManager.getCurrentKeyboardFocusManager().removeKeyEventDispatcher(this);
        if(last != null) hostDetached(token);
        last = null;
    }

    private void syncGeometry() {
        if (hosts.get(canvas) != this) return;
        if (!canvas.isDisplayable()) { close(); return; }
        Window window = SwingUtilities.getWindowAncestor(canvas);
        if(owner != window) {
            changePointer(true);
            if(owner != null) owner.removePropertyChangeListener("graphicsConfiguration",scaleChanged);
            owner=window;
            if(owner != null) owner.addPropertyChangeListener("graphicsConfiguration",scaleChanged);
        }
        if (window == null || !canvas.isShowing() || canvas.getWidth()<1 || canvas.getHeight()<1) {
            if (last != null) update(new Geometry(last.display,0,0,0,0,0,last.bufferScale));
            inside=false; pressedButtons=0;
            return;
        }
        // Swing geometry requires the AWT tree lock. Read it before taking JBR's native AWT lock.
        Point origin = SwingUtilities.convertPoint(canvas,0,0,window);
        int width=canvas.getWidth(), height=canvas.getHeight();
        WaylandPeer api=PeerAccess.api;
        try {
            api.awtLock.invoke(null);
            try {
                Object peer=api.componentPeer.get(window);
                Object surface=peer==null ? null : api.surface.invoke(peer);
                if(surface == null) {
                    if(last!=null) update(new Geometry(last.display,0,0,0,0,0,last.bufferScale));
                    return;
                }
                long display=(long)api.displayPointer.invoke(api.displayInstance.invoke(null));
                long parent=(long)api.surfacePointer.invoke(surface);
                update(new Geometry(display, parent, (int)api.units.invoke(peer,origin.x),
                    (int)api.units.invoke(peer,origin.y), (int)api.size.invoke(peer,width),
                    (int)api.size.invoke(peer,height), (int)api.displayScale.invoke(peer)));
            } finally { api.awtUnlock.invoke(null); }
        } catch (ReflectiveOperationException ex) {
            throw new IllegalStateException("Could not attach to the Wayland player window",ex);
        }
    }

    private void update(Geometry geometry) {
        if (geometry.equals(last)) return;
        if (last != null && last.parent != geometry.parent) changePointer(true);
        hostGeometry(token, geometry.display,geometry.parent,geometry.x,geometry.y,
            geometry.width,geometry.height,geometry.bufferScale);
        last=geometry;
    }

    @Override public void componentMoved(ComponentEvent e) { syncGeometry(); }
    @Override public void componentShown(ComponentEvent e) { syncGeometry(); }
    @Override public void componentHidden(ComponentEvent e) { syncGeometry(); }
    @Override public void componentResized(ComponentEvent e) { syncGeometry(); }
    @Override public void hierarchyChanged(HierarchyEvent e) { syncGeometry(); }
    @Override public void ancestorMoved(HierarchyEvent e) { syncGeometry(); }
    @Override public void ancestorResized(HierarchyEvent e) { syncGeometry(); }

    private boolean mapped() { return last!=null && last.parent!=0 && owner!=null && canvas.isShowing(); }

    /** Whether the player in this window owns the keyboard event. Called on the AWT event thread. */
    public static boolean handlesKeyInWindow(KeyEvent event) {
        for (WaylandPlayerHost host : hosts.values()) {
            if (host.ownsKeyEvent(event)) return true;
        }
        return false;
    }

    private boolean ownsKeyEvent(KeyEvent event) {
        if (!mapped()) return false;
        Component source = event.getComponent();
        return source != null && (source == owner || SwingUtilities.getWindowAncestor(source) == owner);
    }

    @Override public void eventDispatched(AWTEvent event) {
        if (!(event instanceof MouseEvent e) || e.isConsumed() || !mapped()) return;
        Component source = e.getComponent();
        if (source==null || (source!=owner && SwingUtilities.getWindowAncestor(source)!=owner)) return;
        int kind=e.getID();
        if (kind != MouseEvent.MOUSE_CLICKED) changePointer(true);
        if(kind == MouseEvent.MOUSE_CLICKED) return; // A press and release already generate a GTK click.
        Point point = SwingUtilities.convertPoint(source,e.getPoint(),canvas);
        // AWT can dispatch the same wheel tick to both the Canvas and its ancestor if
        // the Canvas has no wheel handler. Preserve repeated ticks from the same device.
        if (e instanceof MouseWheelEvent wheel) {
            if (previousWheel == wheel) return;
            if (previousWheel != null && previousWheel.getComponent() != source &&
                    previousWheel.getWhen() == wheel.getWhen() && point.equals(previousWheelPoint) &&
                    previousWheel.getPreciseWheelRotation() == wheel.getPreciseWheelRotation() &&
                    previousWheel.getModifiersEx() == wheel.getModifiersEx()) return;
            previousWheel = wheel;
            previousWheelPoint = point;
        }
        boolean nowInside = canvas.contains(point);
        if(kind==MouseEvent.MOUSE_EXITED && source==owner) nowInside=false;
        double x=point.x * (double)last.width/canvas.getWidth();
        double y=point.y * (double)last.height/canvas.getHeight();
        if(inside!=nowInside) {
            hostPointer(token,nowInside ? MouseEvent.MOUSE_ENTERED : MouseEvent.MOUSE_EXITED,
                x,y,0,e.getModifiersEx(),0);
            inside=nowInside;
        }
        if(kind==MouseEvent.MOUSE_ENTERED || kind==MouseEvent.MOUSE_EXITED) return;
        if(!nowInside && pressedButtons==0) return;
        if(kind==MouseEvent.MOUSE_PRESSED) {
            pressedButtons |= buttonMask(e.getButton());
            canvas.requestFocusInWindow();
        } else if(kind==MouseEvent.MOUSE_RELEASED) {
            pressedButtons &= ~buttonMask(e.getButton());
        }
        double rotation=e instanceof MouseWheelEvent wheel ? wheel.getPreciseWheelRotation() : 0;
        hostPointer(token,kind,x,y,e.getButton(),e.getModifiersEx(),rotation);
        if (e instanceof MouseWheelEvent) e.consume();
    }

    private static int buttonMask(int button) { return button>0 && button<31 ? 1 << button : 0; }

    @Override public boolean dispatchKeyEvent(KeyEvent e) {
        if (e.isConsumed() || e.getID() == KeyEvent.KEY_TYPED || !ownsKeyEvent(e)) return false;
        // Preserve native OS/window shortcuts such as Alt+F4 and Alt+Tab and the desktop fullscreen shortcut.
        if(e.isAltDown() || e.isMetaDown() || e.getKeyCode()==KeyEvent.VK_F11) return false;
        int unicode=e.getKeyChar()==KeyEvent.CHAR_UNDEFINED ? 0 : e.getKeyChar();
        hostKey(token,e.getID(),e.getKeyCode(),unicode,e.getKeyLocation(),e.getModifiersEx());
        e.consume();
        return true;
    }
}
