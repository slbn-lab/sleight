// Reconstruction of the measured Windows x64 Wider 2.0.0 DSP.
// Build and compare with verify_recovery.py. No VST or platform audio calls.
#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace {
struct Ramp {
  double current = 0, target = 0, step = 0;
  int remaining = 0;
  void set(double value, int frames) {
    if (target == value && frames)
      return;
    target = value;
    remaining = frames;
    if (frames)
      step = (target - current) / frames;
    else
      current = value;
  }
  double next() {
    if (!remaining)
      return target;
    --remaining;
    return current += step;
  }
};

struct Highpass {
  double band = 0, low = 0;
  double next(double input, double g, double denominator, double damping) {
    double high = ((input - low) - damping * band) / denominator;
    double half = high * g;
    double mid = band + half;
    band = mid + half;
    low += 2 * (mid * g);
    return high;
  }
};

struct Channel {
  std::array<std::array<double, 2>, 4> previous_input{}, previous_output{};
  std::array<Highpass, 2> dry_hp{}, wet_hp{};
  std::vector<double> ring;
  int head = 0, parity = 0;
  explicit Channel(int n) : ring(n) {}
  double dispersed(double input, double delay) {
    constexpr double coefficients[] = {.6923878, .9360654322959, .988229522686,
                                       .9987488452737};
    for (int i = 0; i < 4; ++i) {
      const double y = coefficients[i] * (input + previous_output[i][parity]) -
                       previous_input[i][parity];
      previous_input[i][parity] = input;
      previous_output[i][parity] = y;
      input = y;
    }
    parity ^= 1;
    const int n = static_cast<int>(ring.size());
    ring[head] = input;
    head = (head + 1) % n;
    ring[head] = input;
    const int whole = static_cast<int>(delay);
    const double t = (whole + 1.) - delay;
    const int j = head - whole + n;
    const double a = (t + 1) * (t - 2), b = (t - 1) * t;
    return -t * a * .5 * ring[(j - 1) % n] +
           (t + 1) * b * (1. / 6) * ring[j % n] +
           (t - 1) * a * .5 * ring[(j - 2) % n] -
           b * (t - 2) * (1. / 6) * ring[(j - 3) % n];
  }
};

struct Wider {
  double rate;
  std::array<Channel, 2> channels;
  Ramp width, cutoff, low_enabled, mono, bypass;
  double last_frequency = -1, g = 0, denominator = 1, damping = 0;
  std::array<double, 2001> table{};
  explicit Wider(double sr)
      : rate(sr),
        channels{Channel(int(sr * .006) + 8), Channel(int(sr * .006) + 8)} {
    for (int i = 0; i < 2000; ++i)
      table[i] = std::round(std::tan(i * std::acos(-1.) / 4000.) * 1e10) / 1e10;
    table[2000] = 6366.1976713121;
  }
  void configure(double amount, double low, bool fold, bool power, int frames) {
    width.set(amount, frames);
    cutoff.set(low, frames);
    low_enabled.set(low > 0, frames);
    mono.set(fold, frames);
    bypass.set(!power, frames);
  }
  void frequency(double value) {
    if (value == last_frequency)
      return;
    last_frequency = value;
    double hz = (20000. / 1024) * std::exp2(10 * value);
    double p = 2000 * std::min(1., hz / (rate * .5));
    int i = static_cast<int>(p);
    double fraction = p - i;
    g = (1 - fraction) * table[i] + fraction * table[std::min(i + 1, 2000)];
    damping = std::sqrt(2.) + g;
    denominator = g * g + 1 + std::sqrt(2.) * g;
  }
  void process(const float *input, float *out, int frames) {
    for (int n = 0; n < frames; ++n) {
      const double w = width.next(), mix = low_enabled.next(),
                   fold = mono.next(), off = bypass.next();
      frequency(cutoff.next());
      double lr[2];
      for (int c = 0; c < 2; ++c) {
        auto &ch = channels[c];
        const double x = input[2 * n + c];
        const double side =
            ch.dispersed(x, w * rate * .006) * std::min(1., 2 * w);
        const double wet = c ? x - side : x + side;
        lr[c] = wet;
        if (mix > 0) {
          double hi_dry = x, hi_wet = wet;
          for (int s = 0; s < 2; ++s) {
            hi_dry = ch.dry_hp[s].next(hi_dry, g, denominator, damping);
            hi_wet = ch.wet_hp[s].next(hi_wet, g, denominator, damping);
          }
          lr[c] = (hi_wet + (x - hi_dry)) * mix + wet * (1 - mix);
        } else {
          ch.dry_hp = {};
          ch.wet_hp = {};
        }
      }
      double mid = (lr[0] + lr[1]) * .5 * fold;
      for (int c = 0; c < 2; ++c)
        out[2 * n + c] = float((1 - off) * ((1 - fold) * lr[c] + mid) +
                               off * input[2 * n + c]);
    }
  }
};
} // namespace

extern "C" {
void *wider_create(double rate) { return new Wider(rate); }
void wider_set(void *handle, double amount, double low, int mono, int power,
               int smooth) {
  auto &engine = *static_cast<Wider *>(handle);
  engine.configure(amount, low, mono, power,
                   smooth ? int(.05 * engine.rate) : 0);
}
void wider_process(void *handle, const float *in, float *out, int n) {
  static_cast<Wider *>(handle)->process(in, out, n);
}
void wider_free(void *handle) { delete static_cast<Wider *>(handle); }
}
