function r = top(x)
% TOP adds one to the doubled input.
  r = twice(x) + 1;
end

function y = twice(x)
  y = x * 2;
  scale = [1 2 3];
  y = y + scale(2);
end
