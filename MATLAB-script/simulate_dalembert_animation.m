function outFiles = simulate_dalembert_animation(scenario, cfg)
%% Standalone 1D Acoustic d'Alembert Wave Propagation Simulator (.mp4 & .gif)
% Visualizes 1D plane-wave propagation strictly using the project's
% first-principles equations (zero external PDE/FDTD solvers, zero audio hardware):
%   - d'Alembert Solution : p(z,t) = F(z - c*t) + G(z + c*t)
%   - Characteristic Imp. : Z0 = rho0 * c / S0,  Z1 = Z0 / (1 - alpha)
%   - Interface Bounds    : R = (Z1 - Z0)/(Z1 + Z0),  T = 1 + R = 2*Z1/(Z1 + Z0)
%   - Round-Trip & ToF    : t1 = 2*L/c (~12.0 ms),  x = c*dt/2
%
% Usage:
%   simulate_dalembert_animation()               % Default: 'partial_50' (50% Middle)
%   simulate_dalembert_animation('empty')        % Matched pipe (alpha = 0, R = 0)
%   simulate_dalembert_animation('solid_100')    % Solid Clay wall (alpha = 0.99)
%   simulate_dalembert_animation('all')          % Batch-export all 3 scenarios
%
% Outputs saved to: analyze/simulation/dalembert_<scenario>.{mp4,gif}

    % Anchor to repository root regardless of current directory
    scriptDir = fileparts(mfilename('fullpath'));
    repoRoot  = fileparts(scriptDir);
    if ~isempty(repoRoot), cd(repoRoot); end

    if nargin < 1 || isempty(scenario)
        scenario = 'partial_50';
    end
    if nargin < 2 || isempty(cfg)
        cfg = struct();
    end

    % Batch mode: run all 3 core scenarios
    if strcmpi(scenario, 'all')
        list = {'empty', 'partial_50', 'solid_100'};
        outFiles = cell(size(list));
        for idx = 1:numel(list)
            outFiles{idx} = simulate_dalembert_animation(list{idx}, cfg);
        end
        return;
    end

    %% 1. Configurable Physical & Video Parameters (Defaults)
    p.c           = getOpt(cfg, 'c',           346.0);   % Speed of sound [m/s]
    p.rho0        = getOpt(cfg, 'rho0',        1.18);    % Air density [kg/m^3]
    p.L           = getOpt(cfg, 'L',           2.08);    % Effective pipe length [m]
    p.D           = getOpt(cfg, 'D',           0.090);   % Pipe inner diameter [m]
    p.f_hz        = getOpt(cfg, 'f_hz',        1000.0);  % Excitation frequency [Hz]
    p.n_cycles    = getOpt(cfg, 'n_cycles',    2);       % 2-wave burst (matches generate_sound_input.m)
    p.drive_amp   = getOpt(cfg, 'drive_amp',   0.63);    % Realistic lab drive amplitude (~0.63 FS)
    p.x_sed       = getOpt(cfg, 'x_sed',       1.04);    % Sediment interface position (Middle) [m]
    p.R_end       = getOpt(cfg, 'R_end',       -0.55);   % Open pipe end at 1000 Hz (radiation loss into room)
    p.R_spk       = getOpt(cfg, 'R_spk',       +0.55);   % Speaker baffle at z = 0 (partial absorption/compliance)
    p.t_max_ms    = getOpt(cfg, 't_max_ms',    36.1);    % 3 round-trips (Primary + Secondary Wave) [ms]
    p.fps         = getOpt(cfg, 'fps',         30);      % Video frame rate [fps]
    p.slow_factor = getOpt(cfg, 'slow_factor', 600);     % 600x slow-motion (~21.7 s for 36.1 ms)
    p.video_sec   = getOpt(cfg, 'video_sec',   (p.t_max_ms / 1000) * p.slow_factor);
    p.export_mp4  = getOpt(cfg, 'export_mp4',  true);
    p.export_gif  = getOpt(cfg, 'export_gif',  true);
    p.save_preview = getOpt(cfg, 'save_preview', true);  % Saves 1 representative PNG frame for report/check

    % Scenario presets (Area constriction alpha -> Z1 = Z0 / (1 - alpha))
    switch lower(scenario)
        case 'empty'
            alpha = 0.00;
            scenTitle = 'Empty Pipe (Matched: Z_1 = Z_0, R = 0.00)';
        case 'partial_50'
            alpha = 0.50;
            scenTitle = 'Partial Blockage 50% at Middle (x = 1.04 m)';
        case 'solid_100'
            alpha = 0.99;
            scenTitle = 'Solid Non-Porous 100% Wall at Middle (x = 1.04 m)';
        otherwise
            error('Unknown scenario "%s". Use ''empty'', ''partial_50'', ''solid_100'', or ''all''.', scenario);
    end

    %% 2. First-Principles Acoustic Parameters (Strictly Project Equations)
    S0   = pi * (p.D^2) / 4;
    Z0   = p.rho0 * p.c / S0;
    Z1   = Z0 / (1 - alpha);
    R_fw   = (Z1 - Z0) / (Z1 + Z0);        % Forward sediment interface (Z0 -> Z1)
    T_fw   = 1 + R_fw;                     % Pressure continuity at front face: T = 1 + R
    R_rv   = -R_fw;                        % Reverse sediment interface (Z1 -> Z0)
    T_rv   = 1 - R_fw;
    T_pass = T_fw * T_rv;                  % Exact net pass-through: (1 + R)(1 - R) = 1 - R^2

    t1_ms    = (2 * p.L / p.c) * 1000;     % 1 pipe round-trip (~12.02 ms)
    t_sed_ms = (2 * p.x_sed / p.c) * 1000; % 1st sediment echo ToF (~6.01 ms)
    t_max_s  = p.t_max_ms / 1000;
    burstDur = p.n_cycles / p.f_hz;        % 2.0 ms at 1000 Hz

    fprintf('[d''Alembert Sim] Scenario: %s | alpha=%.2f | Z1/Z0=%.2f | R=%+.2f | T_pass=1-R^2=%.2f | t1=%.2f ms\n', ...
            scenario, alpha, Z1/Z0, R_fw, T_pass, t1_ms);

    %% 3. Pure d'Alembert Multi-Bounce Wave-Packet Tracing (0 .. 36.1 ms)
    % Each packet is a 1D traveling wave: amp * burst(t - t0 - dir*(z - z0)/c)
    %   dir = +1 -> Forward Wave  F(z - c*t)
    %   dir = -1 -> Backward Wave G(z + c*t)
    %   zone = 1 -> [0, x_sed],  zone = 2 -> [x_sed, L]
    packets = struct('dir', {}, 'zone', {}, 'amp', {}, 't0', {}, 'z0', {});
    queue   = struct('dir', {+1}, 'zone', {1}, 'amp', {p.drive_amp}, 't0', {0.0}, 'z0', {0.0});

    ampMin = 0.010;
    qHead  = 1;
    while qHead <= numel(queue)
        pk = queue(qHead);
        qHead = qHead + 1;
        if pk.t0 > t_max_s || abs(pk.amp) < ampMin
            continue;
        end
        packets(end+1) = pk; %#ok<AGROW>

        % Propagate packet to next boundary inside its zone
        if pk.dir == +1 && pk.zone == 1
            % Hits sediment interface at z = x_sed
            tHit = pk.t0 + (p.x_sed - pk.z0) / p.c;
            if tHit <= t_max_s
                if abs(R_fw) > 1e-4
                    queue(end+1) = struct('dir', -1, 'zone', 1, 'amp', pk.amp * R_fw, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
                % Exact pass-through into downstream pipe: T_pass = (1 + R)(1 - R) = 1 - R^2
                if abs(T_pass) > 1e-3
                    queue(end+1) = struct('dir', +1, 'zone', 2, 'amp', pk.amp * T_pass, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
            end
        elseif pk.dir == +1 && pk.zone == 2
            % Hits Open Pipe End at z = L (R_end ~ -0.95)
            tHit = pk.t0 + (p.L - pk.z0) / p.c;
            if tHit <= t_max_s
                queue(end+1) = struct('dir', -1, 'zone', 2, 'amp', pk.amp * p.R_end, 't0', tHit, 'z0', p.L); %#ok<AGROW>
            end
        elseif pk.dir == -1 && pk.zone == 2
            % Returns from pipe end and hits sediment interface from right (z = x_sed)
            tHit = pk.t0 + (pk.z0 - p.x_sed) / p.c;
            if tHit <= t_max_s
                if abs(R_rv) > 1e-4
                    queue(end+1) = struct('dir', +1, 'zone', 2, 'amp', pk.amp * R_rv, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
                if abs(T_pass) > 1e-3
                    queue(end+1) = struct('dir', -1, 'zone', 1, 'amp', pk.amp * T_pass, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
            end
        elseif pk.dir == -1 && pk.zone == 1
            % Arrives at Microphone / Speaker end (z = 0) and bounces back into Zone 1
            tHit = pk.t0 + (pk.z0 - 0.0) / p.c;
            if tHit <= t_max_s
                queue(end+1) = struct('dir', +1, 'zone', 1, 'amp', pk.amp * p.R_spk, 't0', tHit, 'z0', 0.0); %#ok<AGROW>
            end
        end
    end
    fprintf('  -> Traced %d d''Alembert wave packets over 0..%.1f ms.\n', numel(packets), p.t_max_ms);

    %% 4. Precompute Spatial Grid & Continuous Microphone Trace (z = 0)
    zGrid  = linspace(0, p.L, 420);
    inZ1   = (zGrid <= p.x_sed);
    inZ2   = ~inZ1;

    tMicGrid = linspace(0, t_max_s, 1800);
    micSig   = zeros(size(tMicGrid));
    for k = 1:numel(packets)
        pk = packets(k);
        if pk.zone == 1
            if pk.dir == +1
                tau = tMicGrid - pk.t0 - (0.0 - pk.z0) / p.c;
            else
                tau = tMicGrid - pk.t0 - (pk.z0 - 0.0) / p.c;
            end
            micSig = micSig + pk.amp * evalBurst(tau, p.f_hz, burstDur);
        end
    end

    %% 5. Prepare Output Directory & Writers
    outDir = fullfile('analyze', 'simulation');
    if ~exist(outDir, 'dir'), mkdir(outDir); end
    if abs(p.f_hz - 1000) < 1e-6
        tag = lower(scenario);
    else
        tag = sprintf('%s_%dHz', lower(scenario), round(p.f_hz));
    end
    mp4Path = fullfile(outDir, sprintf('dalembert_%s.mp4', tag));
    gifPath = fullfile(outDir, sprintf('dalembert_%s.gif', tag));
    pngPath = fullfile(outDir, sprintf('dalembert_%s_preview.png', tag));

    outFiles = struct('mp4', '', 'gif', '', 'preview_png', '');
    if p.export_mp4
        vWriter = VideoWriter(mp4Path, 'MPEG-4');
        vWriter.FrameRate = p.fps;
        vWriter.Quality   = 95;
        open(vWriter);
        outFiles.mp4 = mp4Path;
    end

    %% 6. Setup 4-Panel White Academic Figure (1280 x 760)
    fig = figure('Name', ['d''Alembert Simulation — ' scenario], ...
                 'Color', [1 1 1], ...
                 'Position', [60, 60, 1280, 760], ...
                 'Visible', 'off');

    cBlue   = [0.08, 0.40, 0.75];
    cOrange = [0.90, 0.32, 0.00];
    cDark   = [0.10, 0.12, 0.16];
    cRed    = [0.82, 0.14, 0.14];
    cGrid   = [0.85, 0.87, 0.90];

    % --- Panel 1: Forward Wave F(z - ct) ---
    ax1 = subplot(4, 1, 1);
    hold(ax1, 'on'); grid(ax1, 'on');
    set(ax1, 'Color', [1 1 1], 'GridColor', cGrid, 'FontSize', 10, 'Box', 'on');
    if alpha > 0
        patch(ax1, [p.x_sed p.L p.L p.x_sed], [-0.90 -0.90 0.90 0.90], [1.0 0.95 0.90], 'EdgeColor', 'none', 'FaceAlpha', 0.55);
    end
    xline(ax1, p.x_sed, '--', 'Color', cRed, 'LineWidth', 1.5);
    hF = plot(ax1, zGrid, zeros(size(zGrid)), '-', 'Color', cBlue, 'LineWidth', 2.0);
    ylim(ax1, [-0.90, 0.90]); xlim(ax1, [0, p.L]);
    ylabel(ax1, 'F [FS]', 'FontWeight', 'bold', 'Color', cBlue);
    title(ax1, sprintf('1D d''Alembert Wave Propagation — %s   |   f = %.0f Hz, Drive = %.2f FS, Z_1/Z_0 = %.2f, R = %+.2f, T_{pass} = 1-R^2 = %.2f', ...
          scenTitle, p.f_hz, p.drive_amp, Z1/Z0, R_fw, T_pass), 'FontSize', 11, 'FontWeight', 'bold', 'Color', cDark);
    text(ax1, 0.02, 0.72, 'Lane 1: Forward Wave F(z - ct)  -->', 'Color', cBlue, 'FontWeight', 'bold', 'FontSize', 9.5);
    text(ax1, p.x_sed + 0.03, 0.72, sprintf('Sediment Interface (x = %.2f m)', p.x_sed), 'Color', cRed, 'FontWeight', 'bold', 'FontSize', 9);
    text(ax1, p.L - 0.34, -0.74, sprintf('Open Pipe End (L = %.2f m)', p.L), 'Color', [0.35 0.35 0.35], 'FontSize', 8.5);

    % --- Panel 2: Backward Wave G(z + ct) ---
    ax2 = subplot(4, 1, 2);
    hold(ax2, 'on'); grid(ax2, 'on');
    set(ax2, 'Color', [1 1 1], 'GridColor', cGrid, 'FontSize', 10, 'Box', 'on');
    if alpha > 0
        patch(ax2, [p.x_sed p.L p.L p.x_sed], [-0.90 -0.90 0.90 0.90], [1.0 0.95 0.90], 'EdgeColor', 'none', 'FaceAlpha', 0.55);
    end
    xline(ax2, p.x_sed, '--', 'Color', cRed, 'LineWidth', 1.5);
    hG = plot(ax2, zGrid, zeros(size(zGrid)), '-', 'Color', cOrange, 'LineWidth', 2.0);
    ylim(ax2, [-0.90, 0.90]); xlim(ax2, [0, p.L]);
    ylabel(ax2, 'G [FS]', 'FontWeight', 'bold', 'Color', cOrange);
    text(ax2, 0.02, 0.72, '<--  Lane 2: Returning Echo G(z + ct)', 'Color', cOrange, 'FontWeight', 'bold', 'FontSize', 9.5);

    % --- Panel 3: Total Pressure p(z,t) = F + G ---
    ax3 = subplot(4, 1, 3);
    hold(ax3, 'on'); grid(ax3, 'on');
    set(ax3, 'Color', [1 1 1], 'GridColor', cGrid, 'FontSize', 10, 'Box', 'on');
    if alpha > 0
        patch(ax3, [p.x_sed p.L p.L p.x_sed], [-1.10 -1.10 1.10 1.10], [1.0 0.95 0.90], 'EdgeColor', 'none', 'FaceAlpha', 0.55);
    end
    xline(ax3, p.x_sed, '--', 'Color', cRed, 'LineWidth', 1.5);
    hP = plot(ax3, zGrid, zeros(size(zGrid)), '-', 'Color', cDark, 'LineWidth', 2.2);
    ylim(ax3, [-1.10, 1.10]); xlim(ax3, [0, p.L]);
    xlabel(ax3, 'Pipe Axial Position z [m]', 'FontWeight', 'bold');
    ylabel(ax3, 'F + G [FS]', 'FontWeight', 'bold', 'Color', cDark);
    text(ax3, 0.02, 0.88, 'Total Acoustic Pressure  p(z,t) = F(z - ct) + G(z + ct)', 'Color', cDark, 'FontWeight', 'bold', 'FontSize', 9.5);
    hTimeTxt = text(ax3, p.L - 0.36, 0.88, 't = 0.00 ms', 'FontWeight', 'bold', 'FontSize', 10.5, ...
                    'Color', cBlue, 'BackgroundColor', [0.95 0.97 1.0], 'EdgeColor', cBlue, 'Margin', 3);

    % --- Panel 4: Live Microphone Trace at z = 0 (Primary & Secondary Waves) ---
    ax4 = subplot(4, 1, 4);
    hold(ax4, 'on'); grid(ax4, 'on');
    set(ax4, 'Color', [1 1 1], 'GridColor', cGrid, 'FontSize', 10, 'Box', 'on');
    % Shaded Primary Wave (0..12.0 ms) and Secondary Wave (12.0..36.1 ms)
    patch(ax4, [0 t1_ms t1_ms 0], [-1.05 -1.05 1.05 1.05], [0.88 0.94 1.00], 'EdgeColor', 'none', 'FaceAlpha', 0.55);
    patch(ax4, [t1_ms p.t_max_ms p.t_max_ms t1_ms], [-1.05 -1.05 1.05 1.05], [0.90 0.98 0.91], 'EdgeColor', 'none', 'FaceAlpha', 0.55);
    xline(ax4, t1_ms, ':', 'Color', [0.15 0.15 0.15], 'LineWidth', 1.6);
    if alpha > 0
        xline(ax4, t_sed_ms, '--', 'Color', cOrange, 'LineWidth', 1.3);
        text(ax4, t_sed_ms + 0.30, -0.84, sprintf('Group 2 (ToF = %.1f ms)', t_sed_ms), ...
             'Color', cOrange, 'FontWeight', 'bold', 'FontSize', 8.5);
    end
    text(ax4, 0.35, 0.84, sprintf('Primary Wave (0 - %.1f ms)', t1_ms), ...
         'Color', cBlue, 'FontWeight', 'bold', 'FontSize', 9.5);
    text(ax4, t1_ms + 0.55, 0.84, sprintf('Secondary Wave (%.1f - %.1f ms): Multi-Bounce Reverberation', t1_ms, p.t_max_ms), ...
         'Color', [0.10 0.48 0.18], 'FontWeight', 'bold', 'FontSize', 9.5);
    text(ax4, t1_ms + 0.35, -0.84, sprintf('Group 3: Pipe End (t_1 = %.1f ms)', t1_ms), ...
         'Color', [0.20 0.20 0.20], 'FontWeight', 'bold', 'FontSize', 8.5);

    % Ghost reference of full waveform + live active trace + playhead
    plot(ax4, tMicGrid * 1000, micSig, '-', 'Color', [0.75 0.78 0.82], 'LineWidth', 1.0);
    hMic = plot(ax4, 0, 0, '-', 'Color', cDark, 'LineWidth', 2.0);
    hDot = plot(ax4, 0, 0, 'o', 'MarkerSize', 7, 'MarkerFaceColor', cBlue, 'MarkerEdgeColor', [1 1 1], 'LineWidth', 1.2);
    ylim(ax4, [-1.05, 1.05]); xlim(ax4, [0, p.t_max_ms]);
    xlabel(ax4, 'Time t [ms]  (Slow-Motion Microphone Recording at z = 0)', 'FontWeight', 'bold');
    ylabel(ax4, 'Mic [FS]', 'FontWeight', 'bold', 'Color', cDark);

    %% 7. Render Animation Frames
    nFrames = max(30, round(p.fps * p.video_sec));
    tFrames = linspace(0, t_max_s, nFrames);
    gifStep = max(1, round(p.fps / 15)); % ~15 fps for compact smooth GIF
    gifDelay = gifStep / p.fps;
    gifFirst = true;
    previewFrameIdx = round(nFrames * 0.55); % ~20 ms (shows Primary + active Secondary Wave)

    for iF = 1:nFrames
        tNow = tFrames(iF);
        F_vec = zeros(size(zGrid));
        G_vec = zeros(size(zGrid));

        for k = 1:numel(packets)
            pk = packets(k);
            if pk.zone == 1
                zMask = inZ1;
            else
                zMask = inZ2;
            end
            if pk.dir == +1
                tau = tNow - pk.t0 - (zGrid(zMask) - pk.z0) / p.c;
                F_vec(zMask) = F_vec(zMask) + pk.amp * evalBurst(tau, p.f_hz, burstDur);
            else
                tau = tNow - pk.t0 - (pk.z0 - zGrid(zMask)) / p.c;
                G_vec(zMask) = G_vec(zMask) + pk.amp * evalBurst(tau, p.f_hz, burstDur);
            end
        end
        P_vec = F_vec + G_vec;

        % Update curves
        set(hF, 'YData', F_vec);
        set(hG, 'YData', G_vec);
        set(hP, 'YData', P_vec);
        set(hTimeTxt, 'String', sprintf('t = %5.2f ms', tNow * 1000));

        mMask = (tMicGrid <= tNow);
        tSub  = tMicGrid(mMask) * 1000;
        ySub  = micSig(mMask);
        set(hMic, 'XData', tSub, 'YData', ySub);
        if ~isempty(tSub)
            set(hDot, 'XData', tSub(end), 'YData', ySub(end));
        end
        drawnow limitrate;

        frame = getframe(fig);
        if p.export_mp4
            writeVideo(vWriter, frame);
        end
        if p.export_gif && (mod(iF - 1, gifStep) == 0 || iF == nFrames)
            [imInd, cm] = rgb2ind(frame2im(frame), 256);
            if gifFirst
                imwrite(imInd, cm, gifPath, 'gif', 'LoopCount', Inf, 'DelayTime', gifDelay);
                gifFirst = false;
            else
                imwrite(imInd, cm, gifPath, 'gif', 'WriteMode', 'append', 'DelayTime', gifDelay);
            end
            outFiles.gif = gifPath;
        end
        if p.save_preview && iF == previewFrameIdx
            imwrite(frame2im(frame), pngPath);
            outFiles.preview_png = pngPath;
        end
    end

    if p.export_mp4
        close(vWriter);
    end
    close(fig);

    fprintf('[Success] Saved d''Alembert animation:\n');
    if ~isempty(outFiles.mp4),         fprintf('  - MP4 : %s\n', outFiles.mp4); end
    if ~isempty(outFiles.gif),         fprintf('  - GIF : %s\n', outFiles.gif); end
    if ~isempty(outFiles.preview_png), fprintf('  - PNG : %s\n', outFiles.preview_png); end
end

%% Helper: Clean 2-Cycle Sinusoidal Burst (Exact 2 full waves — no Hann suppression at leading edge)
function y = evalBurst(tau, f_hz, dur)
    y = zeros(size(tau));
    m = (tau >= 0) & (tau <= dur);
    if any(m)
        tm = tau(m);
        y(m) = sin(2 * pi * f_hz * tm);
    end
end

%% Helper: Safe struct option getter
function val = getOpt(s, field, defaultVal)
    if isstruct(s) && isfield(s, field) && ~isempty(s.(field))
        val = s.(field);
    else
        val = defaultVal;
    end
end
