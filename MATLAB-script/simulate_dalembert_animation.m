function outFiles = simulate_dalembert_animation(mode, cfg)
%% FRA362 1D Acoustic d'Alembert Wave Propagation Simulator (Standalone MATLAB Tool)
% Generates synchronized slow-motion GIF animations & preview PNGs strictly
% using the project's first-principles 1D acoustic equations (zero audio hardware,
% zero external solvers):
%   - d'Alembert Solution : p(x,t) = F(x - c*t) + G(x + c*t)
%   - Characteristic Imp. : Z0 = rho0*c/S0,  Z1 = Z0/(1 - alpha)
%   - Interface Bounds    : R = (Z1 - Z0)/(Z1 + Z0) = alpha/(2 - alpha)
%                           T_pass = (1 + R)*(1 - R) = 1 - R^2
%   - Round-Trip & ToF    : t1 = 2*L/c (~12.02 ms),  x_s = c*dt/2
%   - Energy Balance      : E_in = E_reflected + E_transmitted + E_absorbed
%
% Modes:
%   simulate_dalembert_animation()                  % Interactive GUI picker (or 'dual_2wave' in batch)
%   simulate_dalembert_animation('dual_2wave')      % 50% Middle: Pipe + Mic + Lattice | F, G & F+G
%   simulate_dalembert_animation('compare_porous')  % Side-by-side: Non-Porous Clay vs. Porous (E_absorbed > 0)
%   simulate_dalembert_animation('empty')           % Matched empty pipe (alpha = 0, R = 0)
%   simulate_dalembert_animation('solid_100')       % Solid non-porous 100% wall (alpha = 0.99)
%   simulate_dalembert_animation('all')             % Batch-export both core presentation GIFs
%
% Outputs saved to: analyze/simulation/

    % Anchor to repository root regardless of current directory
    scriptDir = fileparts(mfilename('fullpath'));
    repoRoot  = fileparts(scriptDir);
    if ~isempty(repoRoot) && isfolder(fullfile(repoRoot, 'MATLAB-script'))
        cd(repoRoot);
        addpath(scriptDir);
    end

    if nargin < 2 || isempty(cfg)
        cfg = struct();
    end

    % Interactive MATLAB picker when called with no arguments
    if nargin < 1 || isempty(mode)
        if usejava('desktop')
            choices = { ...
                'Dual-View 2-Wave (50% Middle): Pipe + Mic + Lattice | F, G, F+G', ...
                'Comparison: Non-Porous (Clay 50%) vs. Porous (E_absorbed > 0)', ...
                'Batch All Core Presentation GIFs (Dual-View + Comparison)', ...
                'Empty Pipe (alpha = 0, Matched Baseline)', ...
                'Solid 100% Wall (alpha = 0.99, Non-Porous)' ...
            };
            modeKeys = {'dual_2wave', 'compare_porous', 'all', 'empty', 'solid_100'};
            [idx, tf] = listdlg( ...
                'ListString', choices, ...
                'SelectionMode', 'single', ...
                'Name', 'FRA362 d''Alembert Acoustic Simulator', ...
                'PromptString', 'Select simulation scenario to generate (.gif + preview .png):', ...
                'ListSize', [460, 150]);
            if ~tf
                fprintf('[d''Alembert Sim] Cancelled by user.\n');
                outFiles = struct();
                return;
            end
            mode = modeKeys{idx};
        else
            mode = 'dual_2wave';
        end
    end

    mode = lower(strtrim(char(mode)));

    % Batch mode: generate both core presentation GIFs
    if strcmp(mode, 'all')
        outFiles = cell(1, 2);
        outFiles{1} = simulate_dalembert_animation('dual_2wave', cfg);
        outFiles{2} = simulate_dalembert_animation('compare_porous', cfg);
        return;
    end

    %% 1. Shared Physical & Animation Parameters
    p.c         = getOpt(cfg, 'c',         346.0);   % Speed of sound [m/s]
    p.rho0      = getOpt(cfg, 'rho0',      1.18);    % Equilibrium air density [kg/m^3]
    p.L         = getOpt(cfg, 'L',         2.08);    % Pipe length [m]
    p.D         = getOpt(cfg, 'D',         0.090);   % Pipe inner diameter [m] (90 mm)
    p.f_hz      = getOpt(cfg, 'f_hz',      1000.0);  % Excitation frequency [Hz]
    p.n_cycles  = getOpt(cfg, 'n_cycles',  2);       % 2-wave sinusoidal burst (matches lab input)
    p.drive_amp = getOpt(cfg, 'drive_amp', 0.63);    % Realistic lab drive amplitude [FS]
    p.x_sed     = getOpt(cfg, 'x_sed',     1.04);    % Sediment interface position (Middle) [m]
    p.R_end     = getOpt(cfg, 'R_end',     -0.55);   % Open pipe end (radiation loss F_out)
    p.R_spk     = getOpt(cfg, 'R_spk',     +0.55);   % Speaker baffle reflection at x = 0
    p.t_max_ms  = getOpt(cfg, 't_max_ms',  36.1);    % Early (0-12 ms) + Late (12-36.1 ms)
    p.n_frames  = getOpt(cfg, 'n_frames',  260);     % Smooth slow-motion frame count
    p.fps       = getOpt(cfg, 'fps',       11);      % ~23.6 s playback (~655x slow-motion)
    p.export_mp4 = getOpt(cfg, 'export_mp4', false); % Optional MP4 export

    p.burst_dur = p.n_cycles / p.f_hz;               % 2.0 ms at 1000 Hz
    p.t1_ms     = (2.0 * p.L / p.c) * 1000.0;        % 12.02 ms
    p.t_sed_ms  = (2.0 * p.x_sed / p.c) * 1000.0;    % 6.01 ms
    p.t_max_s   = p.t_max_ms / 1000.0;

    outDir = fullfile('analyze', 'simulation');
    if ~isfolder(outDir), mkdir(outDir); end

    %% 2. Dispatch to Requested MATLAB Renderer
    switch mode
        case {'dual_2wave', 'partial_50'}
            outFiles = renderDualView(p, 0.50, 'dalembert_2wave_lattice_50pct', ...
                '50% Middle (1000 Hz 2-Wave)', outDir);
        case 'empty'
            outFiles = renderDualView(p, 0.00, 'dalembert_2wave_lattice_empty', ...
                'Empty Pipe (alpha = 0, R = 0)', outDir);
        case 'solid_100'
            outFiles = renderDualView(p, 0.99, 'dalembert_2wave_lattice_100pct', ...
                'Solid Clay 100% (alpha = 0.99)', outDir);
        case 'compare_porous'
            outFiles = renderComparePorous(p, outDir);
        otherwise
            error('Unknown mode "%s". Use ''dual_2wave'', ''compare_porous'', ''empty'', ''solid_100'', or ''all''.', mode);
    end
end

%% ========================================================================
%  RENDERER 1: Dual-View (Left: Pipe -> Mic -> Lattice | Right: F -> G -> F+G)
% =========================================================================
function outFiles = renderDualView(p, alpha, baseName, scenLabel, outDir)
    Z1_Z0  = 1.0 / (1.0 - alpha);
    R_fw   = (Z1_Z0 - 1.0) / (Z1_Z0 + 1.0);
    T_pass = (1.0 + R_fw) * (1.0 - R_fw);   % 1 - R^2

    fprintf('[MATLAB d''Alembert Tool] Mode: %s | alpha=%.2f | R=%+.2f | T_pass=%.2f\n', ...
            baseName, alpha, R_fw, T_pass);

    [packets, uRays] = tracePackets(p, R_fw, T_pass);
    fprintf('  -> Traced %d wave packets (%d unique lattice rays).\n', numel(packets), size(uRays, 1));

    xGrid   = linspace(0, p.L, 340);
    tMicS   = linspace(0, p.t_max_s, 1400);
    tMicMs  = tMicS * 1000.0;
    micSig  = buildMicTrace(packets, tMicS, p);

    fig = figure('Name', ['FRA362 MATLAB Simulator - ' baseName], ...
                 'Color', 'w', 'Position', [40, 40, 1360, 780], 'Visible', 'off');
    cleanup = onCleanup(@() closeIfValid(fig));

    % Color palette matching presentation purple-academic theme
    cPurp  = [0.36, 0.13, 0.71];
    cDarkP = [0.23, 0.03, 0.39];
    cBlue  = [0.15, 0.39, 0.92];
    cOrng  = [0.92, 0.35, 0.05];
    cRed   = [0.86, 0.15, 0.15];
    cGrn   = [0.09, 0.64, 0.29];
    cSlate = [0.28, 0.33, 0.41];

    % Main title
    annotation(fig, 'textbox', [0.02, 0.945, 0.96, 0.045], ...
        'String', sprintf('1D d''Alembert 2-Wave Simulator (%s, ~655x Slow-Mo): Pipe + Mic + Lattice [Left]  |  F, G & (F+G) [Right]', scenLabel), ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', ...
        'FontSize', 12.5, 'FontWeight', 'bold', 'Color', cDarkP);

    % --- LEFT COLUMN AXES ---
    axPipe = axes('Parent', fig, 'Position', [0.06, 0.78, 0.43, 0.135]);
    axMic  = axes('Parent', fig, 'Position', [0.06, 0.54, 0.43, 0.185]);
    axLat  = axes('Parent', fig, 'Position', [0.06, 0.075, 0.43, 0.395]);

    % --- RIGHT COLUMN AXES ---
    axF    = axes('Parent', fig, 'Position', [0.555, 0.675, 0.42, 0.235]);
    axG    = axes('Parent', fig, 'Position', [0.555, 0.380, 0.42, 0.235]);
    axFG   = axes('Parent', fig, 'Position', [0.555, 0.075, 0.42, 0.245]);

    % 1. Left-Top: Physical Pipe Schematic with Live 2-Wave F & G
    [pipeF, pipeG] = initPipeAxes(axPipe, p, alpha > 0, false, cPurp, cRed, cBlue, cOrng, cSlate, ...
                                  sprintf('Sediment %.0f%% (x_s = %.2f m)', alpha*100, p.x_sed));

    % 2. Left-Middle: Microphone Recording at x = 0
    [lineMic, dotMic] = initMicAxes(axMic, tMicMs, micSig, p, cBlue, cGrn, cOrng, cPurp, ...
                                    'Late Wave (12-36.1 ms): Multi-Bounce', [0.08, 0.50, 0.24]);

    % 3. Left-Bottom: Progressive Space-Time Lattice
    [dynLines, hCur, scatF, scatG] = initLatticeAxes(axLat, uRays, p, cPurp, cRed, cBlue, cOrng, cGrn, cSlate, true);

    % 4. Right 3 Lanes: F, G, F+G
    lineF  = initWaveLane(axF,  xGrid, p, 'Lane 1: Forward 2-Wave Burst  F(x - ct)  -->', 'F [FS]',   [-0.85, 0.85], cBlue, cRed, false);
    lineG  = initWaveLane(axG,  xGrid, p, '<--  Lane 2: Returning 2-Wave Echo  G(x + ct)', 'G [FS]',  [-0.85, 0.85], cOrng, cRed, false);
    lineFG = initWaveLane(axFG, xGrid, p, 'Total Acoustic Pressure:  p(x, t) = F(x - ct) + G(x + ct)', 'F+G [FS]', [-0.98, 0.98], cPurp, cRed, true);

    timeBadge = text(axFG, p.L * 0.98, 0.80, 't = 0.00 ms', ...
        'FontSize', 10, 'FontWeight', 'bold', 'Color', cBlue, ...
        'HorizontalAlignment', 'right', 'VerticalAlignment', 'top', ...
        'BackgroundColor', [0.94, 0.96, 1.0], 'EdgeColor', cBlue, 'Margin', 3);

    % --- Output Files & Frame Loop ---
    gifPath  = fullfile(outDir, [baseName '.gif']);
    prevPath = fullfile(outDir, [baseName '_preview.png']);
    mp4Path  = fullfile(outDir, [baseName '.mp4']);

    vw = [];
    if p.export_mp4
        vw = VideoWriter(mp4Path, 'MPEG-4');
        vw.FrameRate = p.fps;
        vw.Quality = 95;
        open(vw);
    end

    tFramesMs  = linspace(0, p.t_max_ms, p.n_frames);
    [~, prevIdx] = min(abs(tFramesMs - 5.25));
    delaySec   = 1.0 / p.fps;

    for idx = 1:p.n_frames
        tNowMs = tFramesMs(idx);
        tNowS  = tNowMs / 1000.0;

        % Update Lattice progressive rays + moving front dots
        updateLattice(dynLines, uRays, hCur, scatF, scatG, tNowMs);

        % Update Pipe + F, G, F+G
        [Fnow, Gnow] = evalWavesAtT(packets, xGrid, tNowS, p);
        set(pipeF,  'YData', Fnow);
        set(pipeG,  'YData', Gnow);
        set(lineF,  'YData', Fnow);
        set(lineG,  'YData', Gnow);
        set(lineFG, 'YData', Fnow + Gnow);
        set(timeBadge, 'String', sprintf('t = %5.2f ms', tNowMs));

        % Update Mic trace
        mIdx = find(tMicMs <= tNowMs, 1, 'last');
        if isempty(mIdx), mIdx = 1; end
        set(lineMic, 'XData', tMicMs(1:mIdx), 'YData', micSig(1:mIdx));
        set(dotMic,  'XData', tMicMs(mIdx),   'YData', micSig(mIdx));

        drawnow limitrate;
        fr = getframe(fig);
        im = frame2im(fr);

        if idx == prevIdx
            imwrite(im, prevPath);
        end
        if ~isempty(vw)
            writeVideo(vw, fr);
        end
        [A, map] = rgb2ind(im, 128);
        if idx == 1
            imwrite(A, map, gifPath, 'gif', 'LoopCount', Inf, 'DelayTime', delaySec);
        else
            imwrite(A, map, gifPath, 'gif', 'WriteMode', 'append', 'DelayTime', delaySec);
        end
    end

    if ~isempty(vw), close(vw); end
    clear cleanup;

    outFiles = struct('gif', gifPath, 'preview', prevPath);
    if p.export_mp4, outFiles.mp4 = mp4Path; end
    fprintf('[SUCCESS] Saved MATLAB Simulation:\n  - GIF: %s\n  - PNG: %s\n', gifPath, prevPath);
end

%% ========================================================================
%  RENDERER 2: Side-by-Side Non-Porous (Clay 50%) vs. Porous (E_absorbed > 0)
% =========================================================================
function outFiles = renderComparePorous(p, outDir)
    baseName = 'compare_nonporous_vs_porous_50pct';
    fprintf('[MATLAB d''Alembert Tool] Mode: %s (Side-by-Side Comparison)\n', baseName);

    % Left: Non-Porous Clay 50% (E_absorbed = 0)
    [pkNP, raysNP] = tracePackets(p, 1.0/3.0, 8.0/9.0);
    % Right: Porous Leaf/Lava Stone 50% (Conceptual E_absorbed > 0)
    [pkPO, raysPO] = tracePackets(p, 0.12, 0.55);
    fprintf('  -> Non-Porous: %d packets (%d rays) | Porous: %d packets (%d rays)\n', ...
            numel(pkNP), size(raysNP,1), numel(pkPO), size(raysPO,1));

    xGrid  = linspace(0, p.L, 340);
    tMicS  = linspace(0, p.t_max_s, 1400);
    tMicMs = tMicS * 1000.0;
    micNP  = buildMicTrace(pkNP, tMicS, p);
    micPO  = buildMicTrace(pkPO, tMicS, p);
    envNP  = abs(hilbert(micNP));
    envPO  = abs(hilbert(micPO));

    fig = figure('Name', 'FRA362 MATLAB Simulator - Non-Porous vs Porous', ...
                 'Color', 'w', 'Position', [40, 40, 1380, 790], 'Visible', 'off');
    cleanup = onCleanup(@() closeIfValid(fig));

    cPurp  = [0.36, 0.13, 0.71];
    cDarkP = [0.23, 0.03, 0.39];
    cBlue  = [0.15, 0.39, 0.92];
    cOrng  = [0.92, 0.35, 0.05];
    cRed   = [0.75, 0.11, 0.11];
    cGrn   = [0.08, 0.50, 0.24];
    cSlate = [0.28, 0.33, 0.41];

    annotation(fig, 'textbox', [0.02, 0.945, 0.96, 0.045], ...
        'String', 'Non-Porous vs. Porous Acoustic Wave Comparison (50% Middle, 1000 Hz 2-Wave Input)', ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', ...
        'FontSize', 13, 'FontWeight', 'bold', 'Color', cDarkP);

    hTimeBox = annotation(fig, 'textbox', [0.43, 0.902, 0.14, 0.036], ...
        'String', 't = 0.00 ms', 'EdgeColor', cBlue, 'BackgroundColor', [0.94, 0.96, 1.0], ...
        'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', ...
        'FontSize', 10.5, 'FontWeight', 'bold', 'Color', cBlue, 'LineWidth', 1.1);

    % Column Headers
    annotation(fig, 'textbox', [0.04, 0.862, 0.45, 0.035], ...
        'String', 'Non-Porous: Clay 50%  (E_{absorbed} = 0, R = +0.33, T = 0.89)', ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 10.5, 'FontWeight', 'bold', 'Color', cRed);
    annotation(fig, 'textbox', [0.52, 0.862, 0.45, 0.035], ...
        'String', 'Porous: Leaf / Lava Stone 50%  (Conceptual E_{absorbed} > 0)', ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 10.5, 'FontWeight', 'bold', 'Color', cGrn);

    % Left Column (Non-Porous)
    axPipeL = axes('Parent', fig, 'Position', [0.055, 0.725, 0.425, 0.125]);
    axMicL  = axes('Parent', fig, 'Position', [0.055, 0.500, 0.425, 0.175]);
    axLatL  = axes('Parent', fig, 'Position', [0.055, 0.070, 0.425, 0.365]);

    % Right Column (Porous)
    axPipeR = axes('Parent', fig, 'Position', [0.545, 0.725, 0.425, 0.125]);
    axMicR  = axes('Parent', fig, 'Position', [0.545, 0.500, 0.425, 0.175]);
    axLatR  = axes('Parent', fig, 'Position', [0.545, 0.070, 0.425, 0.365]);

    [pFL, pGL] = initPipeAxes(axPipeL, p, true, false, cPurp, cRed, cBlue, cOrng, cSlate, 'Solid Clay (Non-Porous)');
    [pFR, pGR] = initPipeAxes(axPipeR, p, true, true,  cPurp, cGrn, cBlue, cOrng, cSlate, 'Porous Sediment (Absorbs)');

    [mLineL, mDotL] = initMicAxes(axMicL, tMicMs, micNP, p, cBlue, cGrn, cOrng, cPurp, ...
                                  'Late Wave: High Multi-Bounce', cRed);
    [mLineR, mDotR] = initMicAxes(axMicR, tMicMs, micPO, p, cBlue, cGrn, cOrng, cPurp, ...
                                  'Late Wave: Damped (E_{absorbed} > 0)', cGrn);

    % Overlay Hilbert Analytic Envelope E(t) on both Mic panels
    eLineL = plot(axMicL, tMicMs(1), envNP(1), '-', 'Color', [0.85, 0.12, 0.45], 'LineWidth', 2.2);
    eLineR = plot(axMicR, tMicMs(1), envPO(1), '-', 'Color', [0.85, 0.12, 0.45], 'LineWidth', 2.2);
    text(axMicL, p.t_max_ms - 0.5, -0.84, '— Hilbert Envelope E(t)', 'FontSize', 7.8, 'FontWeight', 'bold', ...
         'Color', [0.85, 0.12, 0.45], 'HorizontalAlignment', 'right');
    text(axMicR, p.t_max_ms - 0.5, -0.84, '— Hilbert Envelope E(t)', 'FontSize', 7.8, 'FontWeight', 'bold', ...
         'Color', [0.85, 0.12, 0.45], 'HorizontalAlignment', 'right');

    [dLinesL, hCurL, sFL, sGL] = initLatticeAxes(axLatL, raysNP, p, cPurp, cRed, cBlue, cOrng, cGrn, cSlate, false);
    [dLinesR, hCurR, sFR, sGR] = initLatticeAxes(axLatR, raysPO, p, cPurp, cGrn, cBlue, cOrng, cGrn, cSlate, false);

    % Summary callout badges inside each Lattice
    text(axLatL, p.x_sed + 0.05, 20.5, sprintf('Strong reflection\n& multi-bounce\n(High Late Wave)'), ...
         'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cRed, 'BackgroundColor', [1.0, 0.95, 0.95], ...
         'EdgeColor', cRed, 'Margin', 3);
    text(axLatR, p.x_sed + 0.05, 20.5, sprintf('Energy absorbed\nat every pass\n(Rays fade fast!)'), ...
         'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cGrn, 'BackgroundColor', [0.94, 1.0, 0.95], ...
         'EdgeColor', cGrn, 'Margin', 3);

    gifPath  = fullfile(outDir, [baseName '.gif']);
    prevPath = fullfile(outDir, [baseName '_preview.png']);
    tFramesMs = linspace(0, p.t_max_ms, p.n_frames);
    [~, prevIdx] = min(abs(tFramesMs - 13.75));
    delaySec = 1.0 / p.fps;

    for idx = 1:p.n_frames
        tNowMs = tFramesMs(idx);
        tNowS  = tNowMs / 1000.0;
        hTimeBox.String = sprintf('t = %5.2f ms', tNowMs);

        % Update Left (Non-Porous)
        updateLattice(dLinesL, raysNP, hCurL, sFL, sGL, tNowMs);
        [FL, GL] = evalWavesAtT(pkNP, xGrid, tNowS, p);
        set(pFL, 'YData', FL); set(pGL, 'YData', GL);

        % Update Right (Porous)
        updateLattice(dLinesR, raysPO, hCurR, sFR, sGR, tNowMs);
        [FR, GR] = evalWavesAtT(pkPO, xGrid, tNowS, p);
        set(pFR, 'YData', FR); set(pGR, 'YData', GR);

        % Update Mic traces + Hilbert Analytic Envelope E(t)
        mIdx = find(tMicMs <= tNowMs, 1, 'last');
        if isempty(mIdx), mIdx = 1; end
        set(mLineL, 'XData', tMicMs(1:mIdx), 'YData', micNP(1:mIdx));
        set(eLineL, 'XData', tMicMs(1:mIdx), 'YData', envNP(1:mIdx));
        set(mDotL,  'XData', tMicMs(mIdx),   'YData', envNP(mIdx));
        set(mLineR, 'XData', tMicMs(1:mIdx), 'YData', micPO(1:mIdx));
        set(eLineR, 'XData', tMicMs(1:mIdx), 'YData', envPO(1:mIdx));
        set(mDotR,  'XData', tMicMs(mIdx),   'YData', envPO(mIdx));

        drawnow limitrate;
        fr = getframe(fig);
        im = frame2im(fr);
        if idx == prevIdx
            imwrite(im, prevPath);
        end
        [A, map] = rgb2ind(im, 128);
        if idx == 1
            imwrite(A, map, gifPath, 'gif', 'LoopCount', Inf, 'DelayTime', delaySec);
        else
            imwrite(A, map, gifPath, 'gif', 'WriteMode', 'append', 'DelayTime', delaySec);
        end
    end

    clear cleanup;
    outFiles = struct('gif', gifPath, 'preview', prevPath);
    fprintf('[SUCCESS] Saved MATLAB Comparison Simulation:\n  - GIF: %s\n  - PNG: %s\n', gifPath, prevPath);
end

%% ========================================================================
%  PHYSICS & PLOTTING HELPER FUNCTIONS
% =========================================================================
function [packets, uRays] = tracePackets(p, R_fw, T_pass)
    R_rv = -R_fw;
    packets = struct('dir', {}, 'zone', {}, 'amp', {}, 't0', {}, 'z0', {});
    queue   = struct('dir', {+1}, 'zone', {1}, 'amp', {p.drive_amp}, 't0', {0.0}, 'z0', {0.0});
    rawRays = [];  % [x0, t0_ms, x1, t1_ms, dir, amp_norm]

    qHead = 1;
    while qHead <= numel(queue)
        pk = queue(qHead);
        qHead = qHead + 1;
        if pk.t0 > p.t_max_s || abs(pk.amp) < 0.009
            continue;
        end
        packets(end+1) = pk; %#ok<AGROW>
        an = abs(pk.amp) / p.drive_amp;

        if pk.dir == +1 && pk.zone == 1
            tHit = pk.t0 + (p.x_sed - pk.z0) / p.c;
            rawRays(end+1, :) = [pk.z0, pk.t0*1000, p.x_sed, tHit*1000, +1, an]; %#ok<AGROW>
            if tHit <= p.t_max_s
                if abs(R_fw) > 1e-4
                    queue(end+1) = struct('dir', -1, 'zone', 1, 'amp', pk.amp * R_fw, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
                if abs(T_pass) > 1e-3
                    queue(end+1) = struct('dir', +1, 'zone', 2, 'amp', pk.amp * T_pass, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
            end
        elseif pk.dir == +1 && pk.zone == 2
            tHit = pk.t0 + (p.L - pk.z0) / p.c;
            rawRays(end+1, :) = [pk.z0, pk.t0*1000, p.L, tHit*1000, +1, an]; %#ok<AGROW>
            if tHit <= p.t_max_s
                queue(end+1) = struct('dir', -1, 'zone', 2, 'amp', pk.amp * p.R_end, 't0', tHit, 'z0', p.L); %#ok<AGROW>
            end
        elseif pk.dir == -1 && pk.zone == 2
            tHit = pk.t0 + (pk.z0 - p.x_sed) / p.c;
            rawRays(end+1, :) = [pk.z0, pk.t0*1000, p.x_sed, tHit*1000, -1, an]; %#ok<AGROW>
            if tHit <= p.t_max_s
                if abs(R_rv) > 1e-4
                    queue(end+1) = struct('dir', +1, 'zone', 2, 'amp', pk.amp * R_rv, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
                if abs(T_pass) > 1e-3
                    queue(end+1) = struct('dir', -1, 'zone', 1, 'amp', pk.amp * T_pass, 't0', tHit, 'z0', p.x_sed); %#ok<AGROW>
                end
            end
        elseif pk.dir == -1 && pk.zone == 1
            tHit = pk.t0 + (pk.z0 - 0.0) / p.c;
            rawRays(end+1, :) = [pk.z0, pk.t0*1000, 0.0, tHit*1000, -1, an]; %#ok<AGROW>
            if tHit <= p.t_max_s
                queue(end+1) = struct('dir', +1, 'zone', 1, 'amp', pk.amp * p.R_spk, 't0', tHit, 'z0', 0.0); %#ok<AGROW>
            end
        end
    end

    % Deduplicate overlapping rays by summing normalized amplitudes
    keys = [round(rawRays(:,1), 2), round(rawRays(:,2), 1), ...
            round(rawRays(:,3), 2), round(rawRays(:,4), 1), rawRays(:,5)];
    [uKeys, ~, ic] = unique(keys, 'rows', 'stable');
    uRays = zeros(size(uKeys, 1), 6);
    for r = 1:size(uKeys, 1)
        uRays(r, 1:5) = uKeys(r, :);
        uRays(r, 6)   = sum(rawRays(ic == r, 6));
    end
end

function sig = buildMicTrace(packets, tMicS, p)
    sig = zeros(size(tMicS));
    for k = 1:numel(packets)
        pk = packets(k);
        if pk.zone == 1
            if pk.dir == +1
                tau = tMicS - pk.t0 - (0.0 - pk.z0) / p.c;
            else
                tau = tMicS - pk.t0 - (pk.z0 - 0.0) / p.c;
            end
            sig = sig + pk.amp * evalBurst(tau, p.f_hz, p.burst_dur);
        end
    end
end

function [F, G] = evalWavesAtT(packets, xGrid, tS, p)
    F = zeros(size(xGrid));
    G = zeros(size(xGrid));
    inZ1 = (xGrid <= p.x_sed);
    inZ2 = ~inZ1;
    for k = 1:numel(packets)
        pk = packets(k);
        mask = inZ1;
        if pk.zone == 2, mask = inZ2; end
        if pk.dir == +1
            tau = tS - pk.t0 - (xGrid(mask) - pk.z0) / p.c;
            F(mask) = F(mask) + pk.amp * evalBurst(tau, p.f_hz, p.burst_dur);
        else
            tau = tS - pk.t0 - (pk.z0 - xGrid(mask)) / p.c;
            G(mask) = G(mask) + pk.amp * evalBurst(tau, p.f_hz, p.burst_dur);
        end
    end
end

function y = evalBurst(tau, f_hz, burstDur)
    y = zeros(size(tau));
    m = (tau >= 0.0) & (tau <= burstDur);
    if any(m)
        y(m) = sin(2.0 * pi * f_hz * tau(m));
    end
end

function [pF, pG] = initPipeAxes(ax, p, showSed, isPorous, cPurp, cSed, cBlue, cOrng, cSlate, sedLbl)
    hold(ax, 'on'); axis(ax, 'off');
    xlim(ax, [-0.08, p.L + 0.08]); ylim(ax, [-0.85, 1.15]);
    rectangle(ax, 'Position', [0, -0.76, p.L, 1.52], 'FaceColor', [0.97, 0.98, 0.99], 'EdgeColor', [0.20, 0.25, 0.33], 'LineWidth', 1.6);
    rectangle(ax, 'Position', [-0.07, -0.76, 0.07, 1.52], 'FaceColor', cPurp, 'EdgeColor', [0.23, 0.03, 0.39], 'LineWidth', 1.1);
    if showSed
        % 50-degree steeper incline wedge geometry
        wBase = 0.095;
        if ~isPorous
            patch(ax, [p.x_sed, p.x_sed+wBase, p.x_sed+wBase], [-0.76, -0.76, 0.02], cSed, ...
                  'FaceAlpha', 0.85, 'EdgeColor', [0.50, 0.11, 0.11], 'LineWidth', 1.2);
        else
            patch(ax, [p.x_sed, p.x_sed+wBase, p.x_sed+wBase], [-0.76, -0.76, 0.02], [0.53, 0.94, 0.67], ...
                  'FaceAlpha', 0.88, 'EdgeColor', cSed, 'LineWidth', 1.2, 'LineStyle', ':');
        end
    end
    plot(ax, [0, p.L], [0, 0], '--', 'Color', [0.78, 0.82, 0.88], 'LineWidth', 0.9);
    text(ax, 0.0,   0.82, 'Mic (x=0)', 'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cPurp, 'HorizontalAlignment', 'center', 'VerticalAlignment', 'bottom');
    text(ax, p.x_sed, 0.82, sedLbl,    'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cSed,  'HorizontalAlignment', 'center', 'VerticalAlignment', 'bottom');
    text(ax, p.L,   0.82, 'End (L)',   'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cSlate,'HorizontalAlignment', 'center', 'VerticalAlignment', 'bottom');
    xG = linspace(0, p.L, 340);
    pF = plot(ax, xG, zeros(size(xG)), 'Color', cBlue, 'LineWidth', 2.0);
    pG = plot(ax, xG, zeros(size(xG)), 'Color', cOrng, 'LineWidth', 2.0);
end

function [lMic, dMic] = initMicAxes(ax, tMicMs, micSig, p, cBlue, cGrn, cOrng, cPurp, lateTxt, lateCol)
    hold(ax, 'on'); box(ax, 'on'); grid(ax, 'on');
    set(ax, 'Color', 'w', 'GridAlpha', 0.22);
    patch(ax, [0, p.t1_ms, p.t1_ms, 0], [-0.98, -0.98, 0.98, 0.98], cBlue, 'FaceAlpha', 0.06, 'EdgeColor', 'none');
    patch(ax, [p.t1_ms, p.t_max_ms, p.t_max_ms, p.t1_ms], [-0.98, -0.98, 0.98, 0.98], cGrn, 'FaceAlpha', 0.055, 'EdgeColor', 'none');
    yline(ax, 0, '-', 'Color', [0.80, 0.84, 0.88], 'LineWidth', 0.8);
    xline(ax, p.t_sed_ms, '--', 'Color', cOrng, 'LineWidth', 1.3);
    xline(ax, p.t1_ms,    '--', 'Color', cPurp, 'LineWidth', 1.5);
    plot(ax, tMicMs, micSig, 'Color', [0.80, 0.84, 0.88], 'LineWidth', 1.1);
    lMic = plot(ax, tMicMs(1), micSig(1), 'Color', [0.06, 0.09, 0.16], 'LineWidth', 2.0);
    dMic = plot(ax, tMicMs(1), micSig(1), 'o', 'MarkerFaceColor', cPurp, 'MarkerEdgeColor', 'w', 'MarkerSize', 6.5);
    text(ax, 0.4, 0.80, 'Early Wave (0-12 ms)', 'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cBlue);
    text(ax, 12.6, 0.80, lateTxt, 'FontSize', 8.5, 'FontWeight', 'bold', 'Color', lateCol);
    text(ax, p.t_sed_ms + 0.4, -0.84, 'G1+F2 (6 ms)', 'FontSize', 8.0, 'FontWeight', 'bold', 'Color', cOrng);
    text(ax, p.t1_ms + 0.4,    -0.84, 'G3 Pipe-End (12 ms)', 'FontSize', 8.0, 'FontWeight', 'bold', 'Color', cPurp);
    xlim(ax, [0, p.t_max_ms]); ylim(ax, [-0.98, 0.98]);
    ylabel(ax, 'Mic [FS]', 'FontSize', 9, 'FontWeight', 'bold');
    xlabel(ax, 'Time t [ms]  (Microphone at x = 0)', 'FontSize', 9, 'FontWeight', 'bold');
end

function [dynLines, hCur, scatF, scatG] = initLatticeAxes(ax, uRays, p, cPurp, cSed, cBlue, cOrng, cGrn, cSlate, showFullTags)
    hold(ax, 'on'); box(ax, 'on');
    set(ax, 'Color', 'w', 'YDir', 'reverse', 'YGrid', 'on', 'GridAlpha', 0.22);
    patch(ax, [-0.08, p.L+0.08, p.L+0.08, -0.08], [0, 0, p.t1_ms, p.t1_ms], cBlue, 'FaceAlpha', 0.05, 'EdgeColor', 'none');
    patch(ax, [-0.08, p.L+0.08, p.L+0.08, -0.08], [p.t1_ms, p.t1_ms, p.t_max_ms, p.t_max_ms], cGrn, 'FaceAlpha', 0.045, 'EdgeColor', 'none');
    xline(ax, 0.0,     '-',  'Color', cPurp,  'LineWidth', 2.0);
    xline(ax, p.x_sed, '--', 'Color', cSed,   'LineWidth', 1.5);
    xline(ax, p.L,     ':',  'Color', cSlate, 'LineWidth', 1.5);
    yline(ax, p.t1_ms, '--', 'Color', cPurp,  'LineWidth', 1.5);

    nR = size(uRays, 1);
    dynLines = gobjects(nR, 1);
    for r = 1:nR
        x0 = uRays(r,1); t0 = uRays(r,2); x1 = uRays(r,3); t1 = uRays(r,4);
        d  = uRays(r,5); an = uRays(r,6);
        col = cBlue; if d < 0, col = cOrng; end
        % Faint future ghost ray
        plot(ax, [x0, x1], [t0, t1], '-', 'Color', [col, 0.14], 'LineWidth', 0.9);
        % Dynamic progressive solid ray
        lw = max(0.8, min(3.8, 0.45 + 3.2 * an));
        alp = max(0.20, min(0.95, 0.18 + 0.80 * an));
        dynLines(r) = plot(ax, NaN, NaN, '-', 'Color', [col, alp], 'LineWidth', lw);
    end

    % Slide-21-matched packet tags
    addTag(ax, 0.45, 1.3, 'F0', cBlue);
    addTag(ax, 0.42, 4.7, 'G1', cOrng);
    addTag(ax, 1.56, 4.7, 'F1', cBlue);
    addTag(ax, 1.56, 7.7, 'G2', cOrng);
    if showFullTags
        addTag(ax, 0.42, 7.7,  'F2', cBlue);
        addTag(ax, 0.42, 10.7, 'G3', cOrng);
        addTag(ax, 1.56, 10.7, 'F3', cBlue);
        text(ax, p.L - 0.04, 1.8,  'Early Wave', 'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cBlue, 'HorizontalAlignment', 'right');
        text(ax, p.L - 0.04, 13.8, 'Late Wave',  'FontSize', 8.5, 'FontWeight', 'bold', 'Color', cGrn,  'HorizontalAlignment', 'right');
    end

    hCur  = yline(ax, 0.0, '-', 'Color', [0.06, 0.09, 0.16], 'LineWidth', 1.5);
    scatF = plot(ax, NaN, NaN, 'o', 'MarkerFaceColor', cBlue, 'MarkerEdgeColor', 'w', 'MarkerSize', 7.0);
    scatG = plot(ax, NaN, NaN, 'o', 'MarkerFaceColor', cOrng, 'MarkerEdgeColor', 'w', 'MarkerSize', 7.0);

    xlim(ax, [-0.08, p.L + 0.08]); ylim(ax, [-0.4, p.t_max_ms]);
    xticks(ax, [0, 0.52, 1.04, 1.56, 2.08]);
    xticklabels(ax, {'0.00', '0.52', '1.04 (x_s)', '1.56', '2.08 (L)'});
    xlabel(ax, 'Pipe Position x [m]', 'FontSize', 9.5, 'FontWeight', 'bold');
    ylabel(ax, 'Time t [ms]  (Flows Downward)', 'FontSize', 9.5, 'FontWeight', 'bold');
end

function addTag(ax, xPos, tPos, txt, col)
    text(ax, xPos, tPos, txt, 'FontSize', 8.2, 'FontWeight', 'bold', 'Color', col, ...
         'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', ...
         'BackgroundColor', 'w', 'EdgeColor', col, 'Margin', 1.5);
end

function updateLattice(dynLines, uRays, hCur, scatF, scatG, tNowMs)
    hCur.Value = tNowMs;
    xF = []; yF = []; xG = []; yG = [];
    for r = 1:size(uRays, 1)
        x0 = uRays(r,1); t0 = uRays(r,2); x1 = uRays(r,3); t1 = uRays(r,4); d = uRays(r,5);
        if tNowMs <= t0
            set(dynLines(r), 'XData', NaN, 'YData', NaN);
        elseif tNowMs >= t1
            set(dynLines(r), 'XData', [x0, x1], 'YData', [t0, t1]);
        else
            frac = (tNowMs - t0) / max(1e-9, (t1 - t0));
            xc = x0 + frac * (x1 - x0);
            set(dynLines(r), 'XData', [x0, xc], 'YData', [t0, tNowMs]);
            if d > 0
                xF(end+1) = xc; yF(end+1) = tNowMs; %#ok<AGROW>
            else
                xG(end+1) = xc; yG(end+1) = tNowMs; %#ok<AGROW>
            end
        end
    end
    if isempty(xF), set(scatF, 'XData', NaN, 'YData', NaN); else, set(scatF, 'XData', xF, 'YData', yF); end
    if isempty(xG), set(scatG, 'XData', NaN, 'YData', NaN); else, set(scatG, 'XData', xG, 'YData', yG); end
end

function hLine = initWaveLane(ax, xGrid, p, titleTxt, yLbl, yLim, col, cRed, showX)
    hold(ax, 'on'); box(ax, 'on'); grid(ax, 'on');
    set(ax, 'Color', 'w', 'GridAlpha', 0.22);
    patch(ax, [p.x_sed, p.L, p.L, p.x_sed], [yLim(1), yLim(1), yLim(2), yLim(2)], ...
          [0.99, 0.95, 0.78], 'FaceAlpha', 0.30, 'EdgeColor', 'none');
    xline(ax, p.x_sed, '--', 'Color', cRed, 'LineWidth', 1.4);
    yline(ax, 0, '-', 'Color', [0.80, 0.84, 0.88], 'LineWidth', 0.8);
    hLine = plot(ax, xGrid, zeros(size(xGrid)), 'Color', col, 'LineWidth', 2.2);
    text(ax, 0.03, yLim(2) * 0.84, titleTxt, 'FontSize', 9.2, 'FontWeight', 'bold', 'Color', col);
    xlim(ax, [0, p.L]); ylim(ax, yLim);
    ylabel(ax, yLbl, 'FontSize', 9.2, 'FontWeight', 'bold', 'Color', col);
    if showX
        xlabel(ax, 'Pipe Axial Position x [m]', 'FontSize', 9.5, 'FontWeight', 'bold');
    else
        xticklabels(ax, {});
    end
end

function val = getOpt(s, fieldName, defaultVal)
    if isstruct(s) && isfield(s, fieldName) && ~isempty(s.(fieldName))
        val = s.(fieldName);
    else
        val = defaultVal;
    end
end

function closeIfValid(h)
    if ~isempty(h) && isvalid(h)
        close(h);
    end
end
