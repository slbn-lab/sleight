// One duplex filter per live worker. The graph thread only moves samples;
// the worker owns conversion, the scene, metering, controls and recording.
#include <pipewire/pipewire.h>
#include <stdatomic.h>
#include <sys/eventfd.h>
#include <unistd.h>

#define CAP 16384u
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "real-time counters must be lock-free");

// One producer and one consumer per ring. Release the index only once both
// channels are complete. Unsigned distances survive a counter wrap.
struct ring {
    _Atomic unsigned head, tail;
    float data[2][CAP];
};
static struct ring capture, playback;
static _Atomic unsigned rate, misses;
static _Atomic int state;
static struct pw_thread_loop *loop;
static struct pw_filter *filter;
static void *input[2], *output[2];
static int wake = -1;
static bool started, primed;

static unsigned available(struct ring *r) {
    return atomic_load(&r->head) - atomic_load(&r->tail);
}

static void transfer(struct ring *r, unsigned n, float *channels[2], bool push) {
    _Atomic unsigned *counter = push ? &r->head : &r->tail;
    unsigned pos = atomic_load(counter), offset = pos % CAP;
    unsigned first = SPA_MIN(n, CAP - offset);
    for (int i = 0; i < 2; ++i) {
        float *p = channels[i], *a = r->data[i];
        if (push && p) {
            memcpy(a + offset, p, first * sizeof(float));
            memcpy(a, p + first, (n - first) * sizeof(float));
        } else if (push) {
            memset(a + offset, 0, first * sizeof(float));
            memset(a, 0, (n - first) * sizeof(float));
        } else if (p) {
            memcpy(p, a + offset, first * sizeof(float));
            memcpy(p + first, a, (n - first) * sizeof(float));
        }
    }
    atomic_store(counter, pos + n);
}

static void process(void *data, struct spa_io_position *position) {
    unsigned n = position->clock.duration, hz = position->clock.rate.denom;
    float *in[2], *out[2];
    for (int i = 0; i < 2; ++i) {
        in[i] = pw_filter_get_dsp_buffer(input[i], n);
        out[i] = pw_filter_get_dsp_buffer(output[i], n);
    }
    if (!rate) rate = hz;
    if (hz != rate || hz < 32000 || hz > 192000 || n > CAP/2) {
        state = -1;
    } else if (available(&capture) <= CAP - n) {
        transfer(&capture, n, in, true);
        uint64_t signal = 1;
        (void)write(wake, &signal, sizeof signal);
    } else {
        ++misses;
    }
    // Allow a little headroom for the scene and resamplers. Never wait for
    // Python or replay the last buffer if the worker misses a deadline.
    unsigned ready = available(&playback);
    if (state >= 0 && ready >= n && (primed || ready >= hz * 15 / 1000)) {
        transfer(&playback, n, out, false);
        primed = true;
    } else {
        // Retain queued frames after a late delivery. One silent quantum
        // already buys recovery time without another full startup delay.
        if (primed) ++misses;
        for (int i = 0; i < 2; ++i)
            if (out[i]) memset(out[i], 0, n * sizeof(float));
    }
}

static void changed(void *data, enum pw_filter_state before,
                    enum pw_filter_state after, const char *error) {
    if (after == PW_FILTER_STATE_ERROR || (after == PW_FILTER_STATE_UNCONNECTED && state > 0))
        state = -1;
    else if (after >= PW_FILTER_STATE_PAUSED && state == 0)
        state = 1;
}
static const struct pw_filter_events events = {
    PW_VERSION_FILTER_EVENTS, .state_changed = changed, .process = process
};

static void *port(enum pw_direction direction, const char *name, const char *channel) {
    return pw_filter_add_port(filter, direction, PW_FILTER_PORT_FLAG_MAP_BUFFERS, 1,
        pw_properties_new(PW_KEY_FORMAT_DSP, "32 bit float mono audio",
                          PW_KEY_PORT_NAME, name, PW_KEY_AUDIO_CHANNEL, channel, NULL),
        NULL, 0);
}

int sleight_start(const char *name) {
    pw_init(NULL, NULL);
    wake = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
    if (wake < 0) return -1;
    loop = pw_thread_loop_new("sleight", NULL);
    if (!loop) return -1;
    filter = pw_filter_new_simple(pw_thread_loop_get_loop(loop), name,
        pw_properties_new(PW_KEY_NODE_NAME, name, PW_KEY_MEDIA_TYPE, "Audio",
                          PW_KEY_MEDIA_CATEGORY, "Filter", PW_KEY_MEDIA_ROLE, "DSP",
                          PW_KEY_NODE_AUTOCONNECT, "false", PW_KEY_NODE_LATENCY, "256/48000", NULL),
        &events, NULL);
    if (!filter) return -1;
    input[0] = port(PW_DIRECTION_INPUT, "in_FL", "FL");
    input[1] = port(PW_DIRECTION_INPUT, "in_FR", "FR");
    output[0] = port(PW_DIRECTION_OUTPUT, "out_FL", "FL");
    output[1] = port(PW_DIRECTION_OUTPUT, "out_FR", "FR");
    if (!input[0] || !input[1] || !output[0] || !output[1]) return -1;
    if (pw_filter_connect(filter, PW_FILTER_FLAG_RT_PROCESS, NULL, 0) < 0 ||
        pw_thread_loop_start(loop) < 0) return -1;
    started = true;
    return wake;
}

void sleight_stop(void) {
    if (started) pw_thread_loop_stop(loop);
    if (filter) pw_filter_destroy(filter);
    if (loop) pw_thread_loop_destroy(loop);
    if (wake >= 0) close(wake);
    pw_deinit();
}
int sleight_state(void) { return state; }
unsigned sleight_misses(void) { return misses; }
int sleight_read(float *left, float *right) {
    unsigned hz = rate, n = hz / 100;
    if (!hz || n > 1920 || available(&capture) < n) return 0;
    float *channels[] = {left, right};
    transfer(&capture, n, channels, false);
    return hz;
}
int sleight_write(float *left, float *right, unsigned n) {
    if (n > CAP || available(&playback) > CAP - n) return -1;
    float *channels[] = {left, right};
    transfer(&playback, n, channels, true);
    return 0;
}
