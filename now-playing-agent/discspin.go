package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

// Discspin credentials are separate from the website and history credentials.
// This client never uses a proxy or follows redirects from the local app.
type discspin struct {
	origin      string
	tokenFile   string
	client      *http.Client
	artworkPath string
}

func newDiscspin(tokenFile string) *discspin {
	return &discspin{origin: "http://127.0.0.1:32180", tokenFile: tokenFile,
		client: &http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{Proxy: nil},
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
}

func (source *discspin) token() (string, error) {
	info, err := os.Stat(source.tokenFile)
	if err != nil {
		return "", err
	}
	if !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || info.Size() > 4096 {
		return "", fmt.Errorf("Discspin token must be a private regular file (mode 600)")
	}
	data, err := os.ReadFile(source.tokenFile)
	if err != nil {
		return "", fmt.Errorf("cannot read Discspin token file")
	}
	token := strings.TrimSpace(string(data))
	if token == "" || strings.ContainsAny(token, "\r\n\x00") {
		return "", fmt.Errorf("Discspin token file is empty or invalid")
	}
	return token, nil
}

func (source *discspin) get(ctx context.Context, path string, limit int64) ([]byte, error) {
	parsed, err := url.Parse(path)
	// Only app-relative API paths are accepted. In particular, artworkPath can
	// never redirect the bearer token to a different host or protocol.
	if err != nil || parsed.IsAbs() || parsed.Host != "" || !strings.HasPrefix(parsed.Path, "/v1/") ||
		strings.Contains(parsed.Path, "..") || parsed.Fragment != "" {
		return nil, fmt.Errorf("invalid Discspin artwork path")
	}
	token, err := source.token()
	if err != nil {
		return nil, err
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, source.origin+parsed.String(), nil)
	if err != nil {
		return nil, fmt.Errorf("invalid Discspin request")
	}
	request.Header.Set("Authorization", "Bearer "+token)
	response, err := source.client.Do(request)
	if err != nil {
		return nil, fmt.Errorf("Discspin is unavailable on loopback")
	}
	defer response.Body.Close()
	if response.StatusCode == http.StatusUnauthorized {
		return nil, fmt.Errorf("Discspin token is missing or invalid (HTTP 401)")
	}
	if response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("Discspin returned HTTP %d", response.StatusCode)
	}
	data, err := io.ReadAll(io.LimitReader(response.Body, limit+1))
	if err != nil || int64(len(data)) > limit {
		return nil, fmt.Errorf("invalid Discspin response size")
	}
	return data, nil
}

func (source *discspin) NowPlaying(ctx context.Context) (playback, error) {
	source.artworkPath = ""
	data, err := source.get(ctx, "/v1/playback", 64*1024)
	if os.IsNotExist(err) {
		return playback{}, nil
	} // No token file means the integration is disabled.
	if err != nil {
		return playback{}, err
	}
	var raw struct {
		State           string  `json:"state"`
		PositionSeconds float64 `json:"positionSeconds"`
		ArtworkPath     string  `json:"artworkPath"`
		Track           *struct {
			Title           string  `json:"title"`
			Artist          string  `json:"artist"`
			Album           string  `json:"album"`
			Number          int     `json:"number"`
			DurationSeconds float64 `json:"durationSeconds"`
		} `json:"track"`
	}
	if json.Unmarshal(data, &raw) != nil {
		return playback{}, fmt.Errorf("invalid Discspin playback JSON")
	}
	if raw.State != "playing" {
		return playback{}, nil
	}
	if raw.Track == nil {
		return playback{}, fmt.Errorf("Discspin has no current track")
	}
	value, err := normalizePlayback(playback{Playing: true, Title: raw.Track.Title, Artist: raw.Track.Artist,
		Album: raw.Track.Album, DurationMS: secondsToMilliseconds(raw.Track.DurationSeconds),
		PositionMS: secondsToMilliseconds(raw.PositionSeconds)})
	if err != nil {
		return playback{}, fmt.Errorf("invalid Discspin track metadata")
	}
	// The prefix also identifies physical CD playback at the public API boundary.
	value.TrackKey = fmt.Sprintf("discspin:%d:%s", raw.Track.Number, strings.TrimPrefix(value.TrackKey, "music:metadata:"))
	source.artworkPath = raw.ArtworkPath
	return value, nil
}

func (source *discspin) Artwork(ctx context.Context) (*artwork, error) {
	if source.artworkPath == "" {
		return nil, nil
	}
	data, err := source.get(ctx, source.artworkPath, maximumArtworkBytes)
	if err != nil {
		return nil, err
	}
	contentType := detectArtworkType(data)
	if contentType == "" {
		return nil, fmt.Errorf("unsupported Discspin artwork format")
	}
	return &artwork{Bytes: data, ContentType: contentType}, nil
}

type macMusic struct {
	apple       musicSource
	cd          musicSource
	selected    musicSource
	lastWarning time.Time
}

func configuredMusic(config configuration) *macMusic {
	return &macMusic{apple: newAppleMusic(), cd: newDiscspin(config.discspinTokenFile)}
}

func (source *macMusic) NowPlaying(ctx context.Context) (playback, error) {
	value, err := source.cd.NowPlaying(ctx)
	if err == nil && value.Playing {
		source.selected = source.cd
		return value, nil
	}
	if err != nil && !errors.Is(ctx.Err(), context.Canceled) && time.Since(source.lastWarning) >= time.Minute {
		log.Printf("Discspin: %v; checking Apple Music", err)
		source.lastWarning = time.Now()
	}
	source.selected = source.apple
	return source.apple.NowPlaying(ctx)
}

func (source *macMusic) Artwork(ctx context.Context) (*artwork, error) {
	if source.selected == nil {
		return nil, nil
	}
	return source.selected.Artwork(ctx)
}
