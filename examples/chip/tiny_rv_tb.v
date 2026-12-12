// Testbench for tiny_rv: sums 1..10 in a loop, stores the sum, loads it back into a0 (x10), and checks 55.
module tiny_rv_tb;
    reg clk = 0, rst = 1;
    wire [31:0] pc, x10;
    reg  [31:0] rom [0:15];
    tiny_rv dut(.clk(clk), .rst(rst), .pc_out(pc), .instr(rom[pc[5:2]]), .x10_out(x10));
    always #5 clk = ~clk;
    initial begin
        // hand-assembled RV32I
        rom[0] = 32'h00000293;  // addi t0, x0, 0      sum = 0
        rom[1] = 32'h00100313;  // addi t1, x0, 1      i = 1
        rom[2] = 32'h00b00393;  // addi t2, x0, 11     limit
        rom[3] = 32'h006282b3;  // add  t0, t0, t1     sum += i
        rom[4] = 32'h00130313;  // addi t1, t1, 1      i += 1
        rom[5] = 32'hfe731ce3;  // bne  t1, t2, -8     loop while i != 11
        rom[6] = 32'h00502423;  // sw   t0, 8(x0)
        rom[7] = 32'h00802503;  // lw   a0, 8(x0)
        rom[8] = 32'h0000006f;  // jal  x0, 0          stay here
        @(negedge clk); rst = 0;
        repeat (60) @(negedge clk);
        if (x10 == 32'd55) $display("PASS tiny_rv summed 1..10 = %0d", x10);
        else $display("FAIL x10 = %0d, pc = %0d", x10, pc);
        $finish;
    end
endmodule
